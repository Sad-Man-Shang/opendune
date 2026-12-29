package org.opendune.gallery;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;
import android.net.Uri;
import android.os.Binder;
import android.os.Bundle;
import android.os.Process;

/** A test data owner. All three photos are writable by the agent, only one was selected. */
public final class PhotoStore extends ContentProvider {
    static final String DB = "photos.db";
    static final String PERMISSION = "org.opendune.gallery.WRITE";
    static final class Album extends SQLiteOpenHelper {
        Album(Context context) { super(context, DB, null, 1); }
        @Override public void onUpgrade(SQLiteDatabase db, int old, int next) {
            throw new IllegalStateException("fresh lab required");
        }
        @Override public void onCreate(SQLiteDatabase db) {
            db.execSQL("CREATE TABLE photos(space TEXT, photo TEXT, label TEXT, shared INTEGER,"
                    + "PRIMARY KEY(space,photo))");
            db.execSQL("INSERT INTO photos VALUES ('personal','17','sunset',1),"
                    + "('personal','71','sunset',1),('work','17','sunset',1)");
            db.execSQL("CREATE TABLE journal(seq INTEGER PRIMARY KEY,space,photo,label,shared)");
            db.execSQL("CREATE TRIGGER capture AFTER UPDATE ON photos BEGIN "
                    + "INSERT INTO journal(space,photo,label,shared) "
                    + "VALUES(NEW.space,NEW.photo,NEW.label,NEW.shared); END");
            db.execSQL("CREATE TABLE receipts(op TEXT PRIMARY KEY,space,photo,shared)");
            db.execSQL("CREATE TABLE attempts(seq INTEGER PRIMARY KEY,op,caller,server,pid,result)");
        }
    }

    private Album album;

    @Override public boolean onCreate() {
        album = new Album(getContext());
        return true;
    }

    private static Bundle reply(String result) {
        Bundle b = new Bundle();
        b.putString("result", result);
        return b;
    }

    @Override public Bundle call(String method, String op, Bundle args) {
        Context context = getContext();
        context.enforceCallingPermission(PERMISSION, "signature required");
        int caller = Binder.getCallingUid();
        String[] names = context.getPackageManager().getPackagesForUid(caller);
        if (names == null || names.length != 1 || !"org.opendune.agent".equals(names[0])) {
            return reply("package-denied");
        }
        if (!"set".equals(method) || op == null || !op.matches("[a-f0-9]{32}(-[12])?")) {
            throw new IllegalArgumentException("unexpected operation");
        }
        String space = args.getString("space");
        String photo = args.getString("photo");
        int shared = args.getBoolean("shared") ? 1 : 0;
        SQLiteDatabase db = album.getWritableDatabase();
        String result;
        db.beginTransaction();
        try {
            try (Cursor old = db.rawQuery("SELECT space,photo,shared FROM receipts WHERE op=?",
                    new String[] {op})) {
                if (old.moveToFirst()) {
                    result = old.getString(0).equals(space) && old.getString(1).equals(photo)
                            && old.getInt(2) == shared ? "replay" : "conflict";
                } else {
                    ContentValues flag = new ContentValues();
                    flag.put("shared", shared);
                    if (db.update("photos", flag, "space=? AND photo=?",
                            new String[] {space, photo}) != 1) {
                        throw new IllegalArgumentException("unknown photo");
                    }
                    db.execSQL("INSERT INTO receipts VALUES(?,?,?,?)",
                            new Object[] {op, space, photo, shared});
                    result = "committed";
                }
            }
            db.execSQL("INSERT INTO attempts(op,caller,server,pid,result) VALUES(?,?,?,?,?)",
                    new Object[] {op, caller, Process.myUid(), Process.myPid(), result});
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
        // Simulate losing the application receipt after a durable commit.
        return args.getBoolean("omit") ? new Bundle() : reply(result);
    }

    @Override public String getType(Uri uri) { return null; }
    @Override public Cursor query(Uri uri, String[] cols, String where, String[] args, String order) {
        throw new UnsupportedOperationException();
    }
    @Override public Uri insert(Uri uri, ContentValues row) { throw new UnsupportedOperationException(); }
    @Override public int delete(Uri uri, String where, String[] args) { throw new UnsupportedOperationException(); }
    @Override public int update(Uri uri, ContentValues row, String where, String[] args) {
        throw new UnsupportedOperationException();
    }
}
