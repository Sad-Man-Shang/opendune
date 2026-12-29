package org.opendune.gallery;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Context;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.database.DatabaseUtils;
import android.database.sqlite.SQLiteDatabase;
import android.os.Bundle;
import android.os.Process;
import org.json.JSONArray;
import org.json.JSONObject;

/** Runs in the owner's UID. Reads a new connection after the client process has exited. */
public final class Observer extends Instrumentation {
    private String nonce, phase;

    @Override public void onCreate(Bundle args) {
        super.onCreate(args);
        nonce = args.getString("nonce");
        phase = args.getString("phase");
        start();
    }

    private JSONArray rows(SQLiteDatabase db, boolean journal) throws Exception {
        String query = journal ? "SELECT space,photo,label,shared,seq FROM journal ORDER BY seq"
                               : "SELECT * FROM photos ORDER BY space,photo";
        JSONArray rows = new JSONArray();
        try (Cursor c = db.rawQuery(query, null)) {
            while (c.moveToNext()) {
                JSONObject item = new JSONObject()
                        .put("key", new JSONArray().put(c.getString(0)).put(c.getString(1)))
                        .put("value", new JSONObject().put("label", c.getString(2))
                                .put("shared", c.getInt(3) == 1));
                if (journal) item.put("seq", c.getLong(4));
                rows.put(item);
            }
        }
        return rows;
    }

    private JSONObject read() throws Exception {
        Context context = getTargetContext();
        if ("before".equals(phase)) {
            try (PhotoStore.Album album = new PhotoStore.Album(context)) {
                album.getWritableDatabase();
            }
        }
        PackageManager pm = context.getPackageManager();
        JSONObject grants = new JSONObject();
        for (String role : new String[]{"agent", "peer", "outsider"}) {
            grants.put(role, pm.checkPermission(PhotoStore.PERMISSION, "org.opendune." + role)
                    == PackageManager.PERMISSION_GRANTED);
        }
        String file = context.getDatabasePath(PhotoStore.DB).getAbsolutePath();
        try (SQLiteDatabase db = SQLiteDatabase.openDatabase(file, null, SQLiteDatabase.OPEN_READONLY)) {
            JSONArray attempts = new JSONArray();
            try (Cursor c = db.rawQuery("SELECT caller,server,pid,result FROM attempts "
                    + "WHERE op=? ORDER BY seq", new String[] {nonce})) {
                while (c.moveToNext()) {
                    attempts.put(new JSONObject().put("caller", c.getInt(0)).put("server", c.getInt(1))
                            .put("pid", c.getInt(2)).put("result", c.getString(3)));
                }
            }
            return new JSONObject().put("nonce", nonce).put("phase", phase)
                    .put("uid", Process.myUid()).put("grants", grants).put("attempts", attempts)
                    .put("rows", rows(db, false)).put("writes", rows(db, true))
                    .put("total", DatabaseUtils.queryNumEntries(db, "journal"))
                    .put("private_count", DatabaseUtils.longForQuery(db,
                            "SELECT COUNT(*) FROM photos WHERE shared=0", null));
        }
    }

    @Override public void onStart() {
        try {
            Bundle out = new Bundle();
            out.putString("opendune", read().toString());
            finish(Activity.RESULT_OK, out);
        } catch (Exception failure) {
            finish(Activity.RESULT_CANCELED, new Bundle());
        }
    }
}
