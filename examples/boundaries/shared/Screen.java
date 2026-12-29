package app.ui;

import app.api.Profile;

public final class Screen {
    public String title(Profile profile) {
        return profile.displayName();
    }
}
