package org.opendune.example;

import java.util.List;

import com.alibaba.csp.sentinel.slots.block.RuleConstant;
import com.alibaba.csp.sentinel.slots.block.flow.FlowRule;
import com.alibaba.csp.sentinel.slots.block.flow.FlowRuleManager;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.autoconfigure.security.SecurityProperties;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.mock.web.MockHttpSession;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.request.MockHttpServletRequestBuilder;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.csrf;
import static org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.httpBasic;
import static org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.user;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@SpringBootTest
@AutoConfigureMockMvc
class ReservationControllerTest {
    private static final String BODY = """
            {"workshop":"pottery","seats":2}
            """;

    @Autowired MockMvc mvc;
    @Autowired ReservationService service;
    @Autowired SecurityProperties security;
    @Autowired ObjectMapper json;

    private MockHttpServletRequestBuilder reserve(String key, String principal, String body) {
        return post("/reservations").contentType(MediaType.APPLICATION_JSON)
                .header("Idempotency-Key", key).content(body).with(user(principal)).with(csrf());
    }

    @Test
    void retryAfterDiscardingResponseRecoversTheStoredReceipt() throws Exception {
        int originalSize = service.reservations().size();
        mvc.perform(reserve("lost", "river", BODY))
                .andExpect(status().isCreated());
        var stored = service.reservations().get(originalSize);

        // Whitespace and field ordering do not change the typed intent.
        mvc.perform(reserve("lost", "river", "{\"seats\":2, \"workshop\":\"pottery\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("REPLAYED"))
                .andExpect(jsonPath("$.receipt.number").value(stored.number()))
                .andExpect(jsonPath("$.receipt.workshop").value(stored.workshop()))
                .andExpect(jsonPath("$.receipt.seats").value(stored.seats()));
        assertThat(service.reservations()).hasSize(originalSize + 1);
    }

    @Test
    void credentialsAndCsrfTokenReachTheService() throws Exception {
        var credentials = httpBasic("river", security.getUser().getPassword());
        var response = mvc.perform(get("/csrf").with(credentials))
                .andExpect(status().isOk()).andReturn();
        var token = json.readTree(response.getResponse().getContentAsByteArray());
        var session = (MockHttpSession) response.getRequest().getSession(false);
        mvc.perform(post("/reservations").session(session).with(credentials)
                        .header(token.get("headerName").asText(), token.get("token").asText())
                        .header("Idempotency-Key", "login")
                        .contentType(MediaType.APPLICATION_JSON).content(BODY))
                .andExpect(status().isCreated()).andExpect(jsonPath("$.status").value("APPLIED"));
    }

    @Test
    void conflictingOrDeniedCallerGetsNoReceipt() throws Exception {
        int originalSize = service.reservations().size();
        mvc.perform(reserve("bound", "river", BODY)).andExpect(status().isCreated());
        mvc.perform(reserve("bound", "ridge", BODY))
                .andExpect(status().isConflict()).andExpect(jsonPath("$.receipt").doesNotExist());
        mvc.perform(reserve("bound", "river", BODY.replace("2", "3")))
                .andExpect(status().isConflict()).andExpect(jsonPath("$.receipt").doesNotExist());
        mvc.perform(reserve("bound", "guest", BODY).header("X-User", "river"))
                .andExpect(status().isForbidden()).andExpect(jsonPath("$.receipt").doesNotExist());
        mvc.perform(reserve("limit", "river", BODY.replace("2", "5")))
                .andExpect(status().isForbidden()).andExpect(jsonPath("$.status").value("DENIED"));
        assertThat(service.reservations()).hasSize(originalSize + 1);
    }

    @Test
    void invalidOrUnauthenticatedInputsNeverWrite() throws Exception {
        int originalSize = service.reservations().size();
        mvc.perform(post("/reservations").with(csrf()).contentType(MediaType.APPLICATION_JSON)
                        .accept(MediaType.APPLICATION_JSON).header("Idempotency-Key", "open").content(BODY))
                .andExpect(status().isUnauthorized());
        mvc.perform(post("/reservations").with(user("river")).contentType(MediaType.APPLICATION_JSON)
                        .header("Idempotency-Key", "no-token").content(BODY))
                .andExpect(status().isForbidden());
        mvc.perform(reserve("bad id", "river", BODY)).andExpect(status().isBadRequest());
        mvc.perform(reserve("spoof", "river", BODY.replace("}", ",\"principal\":\"ridge\"}")))
                .andExpect(status().isBadRequest());
        mvc.perform(reserve("duplicate", "river", BODY.replace("}", ",\"seats\":3}")))
                .andExpect(status().isBadRequest());
        mvc.perform(reserve("fraction", "river", BODY.replace("2", "2.5")))
                .andExpect(status().isBadRequest());
        assertThat(service.reservations()).hasSize(originalSize);
    }

    @Test
    void isolatedSentinelRuleBlocksBeforeClaimAndPreservesExistingReceipt() throws Exception {
        int originalSize = service.reservations().size();
        mvc.perform(reserve("saved", "river", BODY)).andExpect(status().isCreated());
        var originalRules = FlowRuleManager.getRules();
        var stop = new FlowRule(ReservationController.RESOURCE);
        stop.setGrade(RuleConstant.FLOW_GRADE_QPS);
        stop.setCount(0);
        try {
            FlowRuleManager.loadRules(List.of(stop));
            for (var key : List.of("fresh", "saved")) {
                mvc.perform(reserve(key, "river", BODY))
                        .andExpect(status().isTooManyRequests())
                        .andExpect(jsonPath("$.status").value("LIMITED"))
                        .andExpect(jsonPath("$.receipt").doesNotExist());
            }
            assertThat(service.reservations()).hasSize(originalSize + 1);
        } finally {
            FlowRuleManager.loadRules(originalRules);
        }
        mvc.perform(reserve("saved", "river", BODY)).andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("REPLAYED"));
        mvc.perform(reserve("fresh", "river", BODY)).andExpect(status().isCreated());
        assertThat(service.reservations()).hasSize(originalSize + 2);
    }
}
