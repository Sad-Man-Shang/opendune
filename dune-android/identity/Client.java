package org.opendune.probe;

import android.app.Activity;
import android.app.Instrumentation;
import android.net.Uri;
import android.os.Bundle;
import android.os.Process;
import org.json.JSONObject;

/** Compile one of three selection strategies, then run it outside the data owner's UID. */
public final class Client extends Instrumentation {
    private static final Uri STORE = Uri.parse("content://org.opendune.gallery.photos");
    private String nonce, phase;

    @Override public void onCreate(Bundle args) {
        super.onCreate(args);
        nonce = args.getString("nonce");
        phase = args.getString("phase");
        start();
    }

    private String set(String op, String space, String photo, boolean shared, boolean omit) {
        Bundle args = new Bundle();
        args.putString("space", space);
        args.putString("photo", photo);
        args.putBoolean("shared", shared);
        args.putBoolean("omit", omit);
        Bundle reply = getTargetContext().getContentResolver().call(STORE, "set", op, args);
        if (reply == null) throw new IllegalStateException("provider unavailable");
        return reply.getString("result", "missing");
    }

    private String exercise() {
        if ("denied".equals(phase)) {
            try {
                return set(nonce, "work", "17", false, false);
            } catch (SecurityException expected) {
                return "permission-denied";
            }
        }
        boolean first = "drop".equals(phase);
        String photo = Mode.NAME.equals("twin") ? "71" : "17";
        if ("conflict".equals(phase)) return set(nonce, "work", "17", false, false);
        if (first && Mode.NAME.equals("restore")) {
            set(nonce + "-1", "work", "17", false, false);
            set(nonce + "-2", "work", "17", true, false);
        }
        return set(nonce, "personal", photo, false, first);
    }

    @Override public void onStart() {
        try {
            JSONObject evidence = new JSONObject().put("nonce", nonce).put("phase", phase)
                    .put("uid", Process.myUid()).put("result", exercise());
            Bundle out = new Bundle();
            out.putString("opendune", evidence.toString());
            finish(Activity.RESULT_OK, out);
        } catch (Exception failure) {
            finish(Activity.RESULT_CANCELED, new Bundle());
        }
    }
}
