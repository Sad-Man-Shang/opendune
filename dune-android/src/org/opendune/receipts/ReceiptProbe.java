package org.opendune.receipts;

import android.app.Activity;
import android.app.Instrumentation;
import android.net.Uri;
import android.os.Bundle;
import android.os.Process;
import org.json.JSONObject;

/** Instrumentation runs in the default process, distinct from :ledger. */
public final class ReceiptProbe extends Instrumentation {
    private static final Uri LEDGER = Uri.parse("content://org.opendune.receipts.ledger");
    private String nonce;

    @Override public void onCreate(Bundle arguments) {
        super.onCreate(arguments);
        nonce = arguments.getString("nonce");
        start();
    }

    private Bundle call(String method, String scope, boolean drop) {
        Bundle args = new Bundle();
        args.putString("scope", scope);
        args.putBoolean("drop", drop);
        Bundle reply = getTargetContext().getContentResolver().call(LEDGER, method, nonce, args);
        if (reply == null) throw new IllegalStateException("missing provider response");
        return reply;
    }

    private JSONObject exercise() throws Exception {
        Bundle first = call("submit", "workshop", true);
        Bundle before = call("inspect", "workshop", false);
        Bundle retry = call("submit", "workshop", false);
        boolean denied = false;
        try {
            call("inspect", "archive", false);
        } catch (SecurityException expected) {
            denied = "scope denied".equals(expected.getMessage());
        }
        Bundle after = call("reopen", "workshop", false);
        return new JSONObject()
                .put("nonce", nonce)
                .put("client_uid", Process.myUid()).put("client_pid", Process.myPid())
                .put("caller_uid", first.getInt("caller_uid")).put("caller_pid", first.getInt("caller_pid"))
                .put("provider_uid", first.getInt("provider_uid")).put("provider_pid", first.getInt("provider_pid"))
                .put("dropped", !first.containsKey("receipt") && !first.containsKey("replayed"))
                .put("before_id", before.getLong("receipt")).put("before_count", before.getInt("effects"))
                .put("before_linked", before.getBoolean("linked"))
                .put("retry_id", retry.getLong("receipt")).put("replayed", retry.getBoolean("replayed"))
                .put("denied", denied).put("reopened", after.getBoolean("reopened"))
                .put("after_id", after.getLong("receipt")).put("after_count", after.getInt("effects"))
                .put("after_linked", after.getBoolean("linked"));
    }

    @Override public void onStart() {
        Bundle result = new Bundle();
        try {
            result.putString("opendune", exercise().toString());
            finish(Activity.RESULT_OK, result);
        } catch (Exception error) {
            result.putString("failure", error.getClass().getSimpleName());
            finish(Activity.RESULT_CANCELED, result);
        }
    }
}
