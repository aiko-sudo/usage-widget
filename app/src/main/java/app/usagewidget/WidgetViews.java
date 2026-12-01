package app.usagewidget;

import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.widget.RemoteViews;

/** Builds the two-row transparent widget RemoteViews. */
public final class WidgetViews {
  private WidgetViews() {}

  /** Compact countdown: 42m / 4h12m / 2d13h. */
  public static String countdown(long resetAtSec) {
    if (resetAtSec <= 0) return "";
    long s = resetAtSec - System.currentTimeMillis() / 1000L;
    if (s <= 0) return "now";
    long m = s / 60L;
    if (m < 60L) return m + "m";
    long h = m / 60L;
    if (h < 48L) return h + "h" + (m % 60L > 0 ? (m % 60L) + "m" : "");
    long d = m / 1440L;
    return d + "d" + (h % 24L > 0 ? (h % 24L) + "h" : "");
  }

  private static String shortErr(String e) {
    if (e == null || e.isEmpty()) return "failed";
    e = e.replace("java.io.IOException: ", "").replace("java.lang.Exception: ", "");
    return e.length() > 16 ? e.substring(0, 16) : e;
  }

  private static void renderRow(RemoteViews v, int barId, int pctId, int restId,
      UsageFetcher.Line l, boolean fresh) {
    // bar fill = REMAINING (colored, grows rightward via clip gravity=right), black = used
    // !fresh = showing last-good fallback -> rest rendered dim as "may be outdated" hint
    int fill = 0;
    int pctColor = 0xFFF2F2F2;
    String pct = "", rest = "wait…";
    if (l != null && l.ok && l.usedPct >= 0) {
      int used = Math.max(0, Math.min(100, l.usedPct));
      fill = 100 - used;
      pct = (100 - used) + "%";
      String cd = countdown(l.resetAt);
      rest = cd.isEmpty() ? "" : " · " + cd;
    } else if (l != null && l.ok) {
      pct = "—";
      rest = "";
    } else if (l != null) {
      rest = shortErr(l.error);
    }
    if (!fresh) pctColor = 0xFF888888;
    v.setInt(barId, "setProgress", fill);
    v.setTextViewText(pctId, pct);
    v.setTextColor(pctId, pctColor);
    v.setTextViewText(restId, rest);
  }

  public static RemoteViews build(Context ctx, UsageFetcher.Snap snap) {
    RemoteViews v = new RemoteViews(ctx.getPackageName(), R.layout.widget_usage);

    UsageFetcher.Line glmGood = null, codexGood = null, agyGood = null, nbGood = null;
    boolean fresh = true;
    if (snap == null || (!snap.glm.ok && !snap.codex.ok && !snap.agy.ok && !snap.nb.ok)) {
      fresh = false;
      glmGood = UsageFetcher.Line.decode(Prefs.getString(ctx, "last_glm", null));
      codexGood = UsageFetcher.Line.decode(Prefs.getString(ctx, "last_codex", null));
      agyGood = UsageFetcher.Line.decode(Prefs.getString(ctx, "last_agy", null));
      nbGood = UsageFetcher.Line.decode(Prefs.getString(ctx, "last_nb", null));
    }
    UsageFetcher.Line glm = snap != null && snap.glm.ok ? snap.glm : glmGood;
    UsageFetcher.Line codex = snap != null && snap.codex.ok ? snap.codex : codexGood;
    UsageFetcher.Line agy = snap != null && snap.agy.ok ? snap.agy : agyGood;
    UsageFetcher.Line nb = snap != null && snap.nb.ok ? snap.nb : nbGood;

    renderRow(v, R.id.glm_bar, R.id.glm_pct, R.id.glm_rest, glm, fresh);
    renderRow(v, R.id.codex_bar, R.id.codex_pct, R.id.codex_rest, codex, fresh);
    renderRow(v, R.id.agy_bar, R.id.agy_pct, R.id.agy_rest, agy, fresh);
    renderRow(v, R.id.nb_bar, R.id.nb_pct, R.id.nb_rest, nb, fresh);

    Intent force = new Intent(ctx, TickReceiver.class);
    force.setAction(TickReceiver.ACTION_FORCE);
    PendingIntent pi = PendingIntent.getBroadcast(ctx, 1, force,
        PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    v.setOnClickPendingIntent(R.id.widget_root, pi);
    return v;
  }
}
