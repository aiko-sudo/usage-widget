package app.usagewidget;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/** Fetches and parses the aggregator's /usage snapshot. */
public final class UsageFetcher {
  private UsageFetcher() {}

  /** One widget row. */
  public static final class Line {
    public boolean ok;
    public int usedPct = -1;      // -1 unknown
    public long resetAt;          // unix seconds, 0 unknown
    public String plan = "";
    public String error = "";

    public String encode() {
      return (ok ? "1" : "0") + "|" + usedPct + "|" + resetAt + "|" + plan;
    }

    public static Line decode(String s) {
      Line l = new Line();
      if (s == null || s.isEmpty()) return null;
      try {
        String[] p = s.split("\\|", -1);
        l.ok = "1".equals(p[0]);
        l.usedPct = Integer.parseInt(p[1]);
        l.resetAt = Long.parseLong(p[2]);
        l.plan = p.length > 3 ? p[3] : "";
        return l;
      } catch (Exception e) {
        return null;
      }
    }
  }

  public static final class Snap {
    public Line glm = new Line();
    public Line codex = new Line();
    public Line agy = new Line();
    public Line nb = new Line();
    public String error = "";
  }

  public static Snap fetch(String baseUrl, String token) throws Exception {
    String sep = baseUrl.contains("?") ? "&" : "?";
    String body = httpGet(baseUrl + sep + "token=" + urlEscape(token));
    JSONObject root = new JSONObject(body);
    Snap snap = new Snap();
    parseGlm(root.optJSONObject("glm"), snap.glm);
    parseCodex(root.optJSONObject("codex"), snap.codex);
    parseAgy(root.optJSONObject("agy"), snap.agy);
    parseNb(root.optJSONObject("nb"), snap.nb);
    if (!snap.glm.ok && !snap.codex.ok && !snap.agy.ok && !snap.nb.ok) {
      String e1 = root.optJSONObject("glm") == null ? "" : root.optJSONObject("glm").optString("error");
      String e2 = root.optJSONObject("codex") == null ? "" : root.optJSONObject("codex").optString("error");
      String e3 = root.optJSONObject("agy") == null ? "" : root.optJSONObject("agy").optString("error");
      String e4 = root.optJSONObject("nb") == null ? "" : root.optJSONObject("nb").optString("error");
      snap.error = firstNonEmpty(e1, e2, e3, e4, "no data");
    }
    return snap;
  }

  private static void parseGlm(JSONObject j, Line out) {
    if (j == null) { out.error = "missing"; return; }
    out.ok = j.optBoolean("ok", false);
    if (j.has("usedPct") && !j.isNull("usedPct")) out.usedPct = j.optInt("usedPct", -1);
    if (j.has("resetAt") && !j.isNull("resetAt")) out.resetAt = j.optLong("resetAt", 0);
    out.plan = j.optString("level", "");
    out.error = j.optString("error", "");
  }

  private static void parseCodex(JSONObject j, Line out) {
    if (j == null) { out.error = "missing"; return; }
    out.ok = j.optBoolean("ok", false);
    out.plan = j.optString("plan", "");
    out.error = j.optString("error", "");
    JSONArray windows = j.optJSONArray("windows");
    if (windows != null && windows.length() > 0) {
      JSONObject w = windows.optJSONObject(0);
      if (w != null) {
        if (!w.isNull("usedPct")) out.usedPct = w.optInt("usedPct", -1);
        if (!w.isNull("resetAt")) out.resetAt = w.optLong("resetAt", 0);
      }
    }
  }

  private static void parseAgy(JSONObject j, Line out) {
    if (j == null) { out.error = "missing"; return; }
    out.ok = j.optBoolean("ok", false);
    if (j.has("usedPct") && !j.isNull("usedPct")) out.usedPct = j.optInt("usedPct", -1);
    if (j.has("resetAt") && !j.isNull("resetAt")) out.resetAt = j.optLong("resetAt", 0);
    out.plan = j.optString("plan", "");
    out.error = j.optString("error", "");
  }

  private static void parseNb(JSONObject j, Line out) {
    if (j == null) { out.error = "missing"; return; }
    out.ok = j.optBoolean("ok", false);
    if (j.has("usedPct") && !j.isNull("usedPct")) out.usedPct = j.optInt("usedPct", -1);
    if (j.has("resetAt") && !j.isNull("resetAt")) out.resetAt = j.optLong("resetAt", 0);
    out.plan = j.optString("plan", "");
    out.error = j.optString("error", "");
  }

  private static String httpGet(String url) throws Exception {
    HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
    c.setConnectTimeout(3000);
    c.setReadTimeout(20000);
    c.setRequestMethod("GET");
    try {
      int code = c.getResponseCode();
      InputStream in = code >= 400 ? c.getErrorStream() : c.getInputStream();
      StringBuilder sb = new StringBuilder();
      if (in != null) {
        BufferedReader r = new BufferedReader(new InputStreamReader(in, StandardCharsets.UTF_8));
        String line;
        while ((line = r.readLine()) != null) sb.append(line).append('\n');
        r.close();
      }
      if (code >= 400) throw new Exception("HTTP " + code + " " + sb.toString().trim().substring(0, Math.min(80, sb.toString().trim().length())));
      return sb.toString();
    } finally {
      c.disconnect();
    }
  }

  private static String firstNonEmpty(String... vals) {
    for (String v : vals) if (v != null && !v.isEmpty()) return v;
    return "";
  }

  private static String urlEscape(String s) {
    return s.replaceAll("([^A-Za-z0-9_.~-])", "%$1");
  }
}
