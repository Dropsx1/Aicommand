/**
 * Zero-VPS 50/50 Smartlink Split-Test Redirector (Cloudflare Worker)
 *
 * Routes:
 *   GET /r/<source>  -> 302 redirect to SMARTLINK_A_URL or SMARTLINK_B_URL with Sub IDs + variant
 *   GET /health      -> 200 JSON health status and active weights
 *
 * Configure in Cloudflare Dashboard -> Workers & Pages -> Settings -> Variables:
 *   SMARTLINK_A_URL  (required) e.g. https://offer-a.example.com/click?offer_id=101
 *   SMARTLINK_B_URL  (optional) e.g. https://offer-b.example.com/click?offer_id=202
 *   SPLIT_WEIGHT_A   (optional) integer 0..100, default "50"
 *   SUB1_PARAM       (optional) default "sub1"   (CrakRevenue: "aff_sub",  LosPollos: "s1")
 *   SUB2_PARAM       (optional) default "sub2"   (CrakRevenue: "aff_sub2", LosPollos: "s2")
 *   SUB3_PARAM       (optional) default "sub3"   (CrakRevenue: "aff_sub3", LosPollos: "s3")
 *   SUB4_PARAM       (optional) default "sub4"   (CrakRevenue: "aff_sub4", LosPollos: "s4")
 *   VARIANT_PARAM    (optional) default "sub5"   (CrakRevenue: "aff_sub5", LosPollos: "s5")
 */

const NO_CACHE_HEADERS = {
  "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
  Pragma: "no-cache",
};

function sanitizeSubId(raw, fallback = "direct", maxLen = 64) {
  if (!raw) return fallback;
  const cleaned = String(raw)
    .trim()
    .replace(/\s+/g, "_")
    .replace(/[^A-Za-z0-9_-]+/g, "")
    .replace(/_{2,}/g, "_")
    .replace(/^[_-]+|[_-]+$/g, "")
    .slice(0, maxLen);
  return cleaned || fallback;
}

function parseWeightA(raw) {
  const parsed = Number.parseInt(String(raw ?? "50"), 10);
  if (Number.isNaN(parsed)) return 50;
  return Math.max(0, Math.min(100, parsed));
}

function chooseOffer(env, weightA) {
  const urlA = (env.SMARTLINK_A_URL || "").trim();
  const urlB = (env.SMARTLINK_B_URL || "").trim();
  if (!urlB || weightA >= 100) {
    return { variant: "A", baseUrl: urlA };
  }
  if (weightA <= 0) {
    return { variant: "B", baseUrl: urlB };
  }
  const roll = Math.random() * 100;
  return roll < weightA
    ? { variant: "A", baseUrl: urlA }
    : { variant: "B", baseUrl: urlB };
}

function buildSmartlinkUrl(baseUrl, env, params) {
  const target = new URL(baseUrl);
  const sub1Key = (env.SUB1_PARAM || "sub1").trim() || "sub1";
  const sub2Key = (env.SUB2_PARAM || "sub2").trim() || "sub2";
  const sub3Key = (env.SUB3_PARAM || "sub3").trim() || "sub3";
  const sub4Key = (env.SUB4_PARAM || "sub4").trim() || "sub4";
  const variantKey = (env.VARIANT_PARAM ?? "sub5").trim();

  if (params.sub1) target.searchParams.set(sub1Key, sanitizeSubId(params.sub1, "direct"));
  if (params.sub2) target.searchParams.set(sub2Key, sanitizeSubId(params.sub2, ""));
  if (params.sub3) target.searchParams.set(sub3Key, sanitizeSubId(params.sub3, ""));
  if (params.sub4) target.searchParams.set(sub4Key, sanitizeSubId(params.sub4, "channel_link"));
  if (params.variant && variantKey) target.searchParams.set(variantKey, params.variant);

  return target.toString();
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const weightA = parseWeightA(env.SPLIT_WEIGHT_A);

    if (url.pathname === "/health") {
      return new Response(
        JSON.stringify({
          status: "ok",
          split_weight_a: weightA,
          split_weight_b: 100 - weightA,
        }),
        {
          status: 200,
          headers: { "Content-Type": "application/json", ...NO_CACHE_HEADERS },
        }
      );
    }

    if (!env.SMARTLINK_A_URL) {
      return new Response("SMARTLINK_A_URL is not configured.", { status: 500 });
    }

    const match = url.pathname.match(/^\/r\/([^/]+)\/?$/);
    if (!match) {
      return new Response("Not Found", { status: 404, headers: NO_CACHE_HEADERS });
    }

    const sub1 = sanitizeSubId(decodeURIComponent(match[1]), "direct");
    const sub2 = url.searchParams.get("sub2") || "";
    const sub3 = url.searchParams.get("sub3") || "";
    const sub4 = url.searchParams.get("sub4") || "channel_link";

    const { variant, baseUrl } = chooseOffer(env, weightA);
    const destination = buildSmartlinkUrl(baseUrl, env, {
      sub1,
      sub2,
      sub3,
      sub4,
      variant,
    });

    return new Response(null, {
      status: 302,
      headers: {
        Location: destination,
        ...NO_CACHE_HEADERS,
      },
    });
  },
};
