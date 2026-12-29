package app.api;

import app.storage.Database;

public final class Profile {
    public String displayName() {
        return new Database().lookup();
    }
}
