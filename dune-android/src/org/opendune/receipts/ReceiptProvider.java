package org.opendune.receipts;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.net.Uri;
import android.os.Binder;
import android.os.Bundle;
import android.os.Process;

/** Private, process-local owner of the SQLite connection. */
public final class ReceiptProvider extends ContentProvider {
    private SQLiteDatabase db;

    @Override public boolean onCreate() {
        db = open();
        db.execSQL("CREATE TABLE IF NOT EXISTS operations ("
                + "id INTEGER PRIMARY KEY, scope TEXT NOT NULL, request TEXT NOT NULL,"
                + "UNIQUE(scope, request))");
        // Deliberately no uniqueness constraint on the effects we want to count.
        db.execSQL("CREATE TABLE IF NOT EXISTS effects (receipt INTEGER NOT NULL)");
        return true;
    }

    private SQLiteDatabase open() {
        return getContext().openOrCreateDatabase("ledger.db", 0, null);
    }

    private long find(String scope, String nonce) {
        try (Cursor rows = db.rawQuery(
                "SELECT id FROM operations WHERE scope=? AND request=?",
                new String[]{scope, nonce})) {
            return rows.moveToFirst() ? rows.getLong(0) : 0;
        }
    }

    private void submit(String scope, String nonce, boolean drop, Bundle result) {
        long id;
        boolean replayed;
        db.beginTransaction();
        try {
            id = find(scope, nonce);
            replayed = id != 0;
            if (!replayed) {
                ContentValues operation = new ContentValues();
                operation.put("scope", scope);
                operation.put("request", nonce);
                id = db.insertOrThrow("operations", null, operation);
                ContentValues effect = new ContentValues();
                effect.put("receipt", id);
                db.insertOrThrow("effects", null, effect);
            }
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
        // Inject application-level receipt loss only after committing the effect.
        if (!drop) {
            result.putLong("receipt", id);
            result.putBoolean("replayed", replayed);
        }
    }

    private void inspect(String scope, String nonce, Bundle result) {
        long id = find(scope, nonce);
        result.putLong("receipt", id);
        try (Cursor rows = db.rawQuery("SELECT COUNT(*), MIN(receipt), MAX(receipt) FROM effects",
                null)) {
            rows.moveToFirst();
            result.putInt("effects", rows.getInt(0));
            result.putBoolean("linked", id > 0 && rows.getLong(1) == id && rows.getLong(2) == id);
        }
    }

    @Override public synchronized Bundle call(String method, String nonce, Bundle args) {
        int uid = Binder.getCallingUid();
        int pid = Binder.getCallingPid();
        if (uid != Process.myUid()) throw new SecurityException("unknown caller");
        String scope = args.getString("scope");
        // The demo principal has access to precisely one application scope.
        if (!"workshop".equals(scope)) throw new SecurityException("scope denied");
        if (nonce == null || !nonce.matches("[0-9a-f]{16,128}")) {
            throw new IllegalArgumentException("invalid request");
        }
        Bundle out = new Bundle();
        out.putInt("caller_uid", uid);
        out.putInt("caller_pid", pid);
        out.putInt("provider_uid", Process.myUid());
        out.putInt("provider_pid", Process.myPid());
        switch (method) {
            case "submit":
                submit(scope, nonce, args.getBoolean("drop"), out);
                break;
            case "inspect":
                inspect(scope, nonce, out);
                break;
            case "reopen":
                SQLiteDatabase previous = db;
                previous.close();
                db = open();
                out.putBoolean("reopened", !previous.isOpen() && previous != db && db.isOpen());
                inspect(scope, nonce, out);
                break;
            default:
                throw new IllegalArgumentException("unknown method");
        }
        return out;
    }

    @Override public Cursor query(Uri uri, String[] projection, String selection,
            String[] selectionArgs, String sortOrder) { throw new UnsupportedOperationException(); }
    @Override public String getType(Uri uri) { return null; }
    @Override public Uri insert(Uri uri, ContentValues values) { throw new UnsupportedOperationException(); }
    @Override public int delete(Uri uri, String selection, String[] args) { throw new UnsupportedOperationException(); }
    @Override public int update(Uri uri, ContentValues values, String selection, String[] args) {
        throw new UnsupportedOperationException();
    }
}
