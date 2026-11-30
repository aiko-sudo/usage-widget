package app.usagewidget;

import android.content.Context;
import android.content.SharedPreferences;

/** Tiny prefs wrapper. Empty stored value = fall back to BuildConfig defaults. */
public final class Prefs {
  private static final String FILE = "usage";

  public static SharedPreferences get(Context c) {
    return c.getSharedPreferences(FILE, Context.MODE_PRIVATE);
  }

  public static String serverUrl(Context c) {
    String v = get(c).getString("server_url", "");
    return v.isEmpty() ? BuildConfig.SERVER_DEFAULT : v;
  }

  public static String backupUrl(Context c) {
    String v = get(c).getString("backup_url", "");
    return v.isEmpty() ? BuildConfig.BACKUP_DEFAULT : v;
  }

  public static String token(Context c) {
    String v = get(c).getString("token", "");
    return v.isEmpty() ? BuildConfig.TOKEN_DEFAULT : v;
  }

  public static long intervalMs(Context c) {
    long min = get(c).getLong("interval_min", 15);
    if (min < 5) min = 5;
    return min * 60_000L;
  }

  public static void put(Context c, String key, String value) {
    get(c).edit().putString(key, value).apply();
  }

  public static void putLong(Context c, String key, long value) {
    get(c).edit().putLong(key, value).apply();
  }

  public static long getLong(Context c, String key, long def) {
    return get(c).getLong(key, def);
  }

  public static String getString(Context c, String key, String def) {
    return get(c).getString(key, def);
  }
}
