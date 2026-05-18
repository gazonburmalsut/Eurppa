/* ═══════════════════════════════════════════════
   DG NEIRO STUDIO — Main JS (v3)
   Full chat flow: Style → Photos → Tariff → Pay (delay-timer) → Wishes → Submit → Poll result
═══════════════════════════════════════════════ */
"use strict";

const BOT_URL = "https://t.me/neiro_whodg_bot";
const CHANNEL_URL = "https://t.me/neiro_whodg";
const CARD_NUMBER = "2202208322033490";
const CARD_RECIPIENT = "Darya G.";
const PRIVACY_URL =
  "https://telegra.ph/Neiro-Studio--Usloviya-ispolzovaniya-03-31";

// API base — Vercel proxy /api/* → Railway bot
const API_BASE =
  window.NEIRO_API_BASE ||
  (window.location.hostname === "localhost" ||
  window.location.hostname === "127.0.0.1"
    ? "http://localhost:8080"
    : "");

/* ══════════════════════════════════════════
   TWEMOJI — replace native OS emoji with Twitter-style flat SVG
   --------------------------------------------------------------------------
   The CDN script tag in index.html loads `window.twemoji` (~5 KB). We parse
   `document.body` once on DOM ready and re-parse subtrees whenever we inject
   dynamic content (chat messages, option pills, cookie bar, FAB hint).
   `parse` is idempotent: running it twice on the same node is a no-op
   because Twemoji replaces unicode codepoints with `<img class="emoji">`
   and skips elements that already contain emoji images.

   Fails silently if Twemoji didn't load — content still renders with the
   OS's native emoji font, just without the unified Twitter look.
========================================== */
window.applyTwemoji = function applyTwemoji(root) {
  const tw = window.twemoji;
  if (!tw || typeof tw.parse !== "function") return;
  try {
    tw.parse(root || document.body, {
      folder: "svg",
      ext: ".svg",
      base: "https://cdn.jsdelivr.net/gh/jdecked/twemoji@15.1.0/assets/",
    });
  } catch (err) {
    // Log once, never throw — emoji rendering is purely cosmetic.
    if (!window.__twemojiWarned) {
      window.__twemojiWarned = true;
      console.warn("Twemoji parse failed:", err);
    }
  }
};

/* ══════════════════════════════════════════
   CLIENT SESSION + BALANCE (persists per browser)
══════════════════════════════════════════ */
const STORAGE_KEY = "dg_neiro_client_v3";
const CHAT_HISTORY_KEY = "dg_neiro_chat_history";
const COOKIE_CONSENT_KEY = "dg_neiro_cookie_ok";

/* DOM ids and chat-flow state names — extracted to constants so SonarJS
   `S1192` (no-duplicate-string) stops flagging them as duplicates. */
const CHAT_MESSAGES_ID = "chatMessages";
const STEP_WAITING_RESULT = "waiting_result";
const STEP_SESSION_DONE = "session_done";

function getClientData() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return { session: _newSession(), balance: 0, orders: [] };
    const data = JSON.parse(raw);
    if (!data.session) data.session = _newSession();
    return data;
  } catch {
    return { session: _newSession(), balance: 0, orders: [] };
  }
}
function _newSession() {
  return (
    "web_" + Math.random().toString(36).slice(2, 10) + Date.now().toString(36)
  );
}
function saveClientData(data) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(data));
  } catch {}
}
function getBalance() {
  return getClientData().balance || 0;
}
function getSession() {
  return getClientData().session;
}
function setBalance(n) {
  const d = getClientData();
  d.balance = Math.max(0, Math.round(n));
  saveClientData(d);
}
function addOrder(order) {
  const d = getClientData();
  if (!d.orders) d.orders = [];
  d.orders.push({ ...order, time: Date.now() });
  saveClientData(d);
}

/* ══════════════════════════════════════════
   DATA — styles & pricing
══════════════════════════════════════════ */
// Popular = golden outline. Expanded to include top-performing styles.
const POPULAR_STYLE_CODES = new Set(["old_money", "linkedin_pro", "cinematic"]);
// New = silver/blue badge for fresh/trending styles.
const NEW_STYLE_CODES = new Set(["night_glam", "dream_studio", "bouquet"]);
// Styles that are services — require wishes and behave slightly differently.
const SERVICE_STYLE_CODES = new Set(["retouch_clean"]);
// Styles where wardrobe/mood instructions HEAVILY affect the result.
// Wishes are not technically required (user can still skip), but we show a
// stronger warning so they don't expect a specific outfit/mood without saying so.
const WISHES_HEAVILY_RECOMMENDED = new Set([
  "dream_studio",
  "beauty",
  "cafe_aesthetic",
  "night_glam",
  "vintage_dinner",
  "riviera_summer",
  "spring_bloom",
  "bouquet",
]);
// Holiday-themed styles — shimmering coloured border (palette set per-style via CSS vars).
// Holds codes that should render with the .is-holiday treatment in the chat picker.
const HOLIDAY_STYLE_CODES = new Set();
// Holiday styles whose pick opens a sub-scenario picker instead of going straight to refs.
// Map: styleCode -> { scenarios: [...], pickerTitle, pickerEmoji, defaultPalette? }
const HOLIDAY_SCENARIO_MAP = new Map();

const STYLES_LIST = [
  {
    code: "old_money",
    icon: "👔",
    name: "Old Money",
    desc: "Светлый интерьер, бежевые тона, мягкий дневной свет — спокойный и дорогой образ.",
  },
  {
    code: "linkedin_pro",
    icon: "💼",
    name: "LinkedIn Pro",
    desc: "Нейтральный фон, собранный образ, взгляд в камеру — headshot для резюме или профиля.",
  },
  {
    code: "cinematic",
    icon: "🎬",
    name: "Cinematic Film",
    desc: "Тёплые тени, мягкий расфокус и атмосфера дорогого кино — самый универсальный стиль.",
  },
  {
    code: "beauty",
    icon: "💎",
    name: "Beauty Cover",
    desc: "Студийный крупный план, чистый свет и аккуратная ретушь — кадр как с обложки журнала.",
  },
  {
    code: "vintage_dinner",
    icon: "🕯️",
    name: "Vintage Dinner",
    desc: "Свечи, бархат, тёплый вечер — образ в духе старого Голливуда.",
  },
  {
    code: "night_glam",
    icon: "✨",
    name: "Night Glam",
    desc: "Ночной город, эффектный наряд и свет фар — яркий вечерний кадр.",
  },
  {
    code: "bw_editorial",
    icon: "🖤",
    name: "B&W Editorial",
    desc: "Чёрно-белый портрет с жёстким контрастом теней — строго и графично.",
  },
  {
    code: "street_style",
    icon: "🏙️",
    name: "Street Style",
    desc: "Городская улица, непринуждённый стиль — как кадр с обычной прогулки.",
  },
  {
    code: "k_portrait",
    icon: "🪞",
    name: "Soft Selfie",
    desc: "Нежный портрет с сияющей кожей и мягким пастельным светом.",
  },
  {
    code: "cafe_aesthetic",
    icon: "☕",
    name: "Café Aesthetic",
    desc: "Стильное кафе, тёплый свет и атмосфера неспешного утра.",
  },
  {
    code: "riviera_summer",
    icon: "🌊",
    name: "Riviera Summer",
    desc: "Средиземноморская терраса, лёгкая одежда и летнее солнце.",
  },
  {
    code: "spring_bloom",
    icon: "🌷",
    name: "Spring Bloom",
    desc: "Весенняя улица, цветущие деревья и мягкий утренний свет.",
  },
  {
    code: "bouquet",
    icon: "💐",
    name: "Bouquet Portrait",
    desc: "Белое платье, охапка цветов и нежный естественный свет.",
  },
  {
    code: "dream_studio",
    icon: "💫",
    name: "Dream Studio",
    desc: "Развевающаяся ткань, парящие капли воды и яркий контровый луч — арт-кадр.",
  },
  {
    code: "russia_day",
    icon: "🎀",
    name: "12 июня · День России",
    desc: "Праздничный летний портрет ко Дню России — 6 сценариев на выбор.",
  },
  {
    code: "family_set",
    icon: "🏡",
    name: "Семейные фотосеты",
    desc: "Тёплый семейный кадр на 2–5 человек — 6 уютных сценариев.",
  },
  {
    code: "funny_set",
    icon: "😂",
    name: "Кино, мемы и приколы",
    desc: "Смешной фотосет в кино-эстетике без косплея — 3 сценария на выбор.",
    comingSoon: true,
  },
  {
    code: "retouch_clean",
    icon: "🪄",
    name: "Retouch & Clean",
    desc: "Убираем с готового фото лишнее — людей, предметы, дефекты. Обязательно опишите что именно.",
  },
];

/* ══════════════════════════════════════════
   HOLIDAY SCENARIOS — generic sub-scenario picker
   --------------------------------------------------------------------------
   Each holiday-themed style registers its scenarios into HOLIDAY_SCENARIO_MAP
   (keyed by style code) and adds its style code to HOLIDAY_STYLE_CODES so it
   gets the .is-holiday treatment on the chat-style-pill.

   Scenario shape:
     { code, icon, name, desc, promptOverride,
       variantA?, variantB? }      (variantA/B optional — when both are set
                                   the picker shows an extra A/B step.)
   Variant shape:
     { key: 'a'|'b', icon, label, shortDesc, prompt }
   Picker copy on each registry entry:
     { pickerEmoji, pickerTitle, pickerSub, uploadHint, uploadSub }
══════════════════════════════════════════ */

function _holidayScenarioSupportsVariantChoice(scenario) {
  return Boolean(scenario && scenario.variantA && scenario.variantB);
}

function _buildHolidayScenariosGrid(styleCode) {
  const cfg = HOLIDAY_SCENARIO_MAP.get(styleCode);
  if (!cfg) return "";
  return (
    '<div class="scenario-grid">' +
    cfg.scenarios
      .map(
        (s) =>
          `<button class="scenario-btn" type="button"` +
          ` onclick="window.onHolidayScenarioPick('${styleCode}','${s.code}')"` +
          ` aria-label="${s.name}">` +
          `<span class="sb-icon">${s.icon}</span>` +
          `<span class="sb-name">${s.name}</span>` +
          `<span class="sb-desc">${s.desc}</span>` +
          "</button>",
      )
      .join("") +
    "</div>"
  );
}

function _buildHolidayVariantGrid(styleCode, scenarioCode) {
  const cfg = HOLIDAY_SCENARIO_MAP.get(styleCode);
  if (!cfg) return "";
  const scenario = cfg.scenarios.find((s) => s.code === scenarioCode);
  if (!scenario || !_holidayScenarioSupportsVariantChoice(scenario)) return "";
  const a = scenario.variantA;
  const b = scenario.variantB;
  return (
    '<div class="variant-grid">' +
    `<button class="variant-btn variant-btn--a" type="button"` +
    ` onclick="window.onHolidayVariantPick('${styleCode}','${scenarioCode}','a')"` +
    ` aria-label="${a.label}">` +
    `<span class="vb-icon">${a.icon}</span>` +
    `<span class="vb-name">${a.label}</span>` +
    `<span class="vb-desc">${a.shortDesc}</span>` +
    "</button>" +
    `<button class="variant-btn variant-btn--b" type="button"` +
    ` onclick="window.onHolidayVariantPick('${styleCode}','${scenarioCode}','b')"` +
    ` aria-label="${b.label}">` +
    `<span class="vb-icon">${b.icon}</span>` +
    `<span class="vb-name">${b.label}</span>` +
    `<span class="vb-desc">${b.shortDesc}</span>` +
    "</button>" +
    "</div>"
  );
}

function showHolidayScenarioPicker(styleCode) {
  const cfg = HOLIDAY_SCENARIO_MAP.get(styleCode);
  if (!cfg) return;
  hideOpts();
  addMsg(
    "bot",
    `<strong>${cfg.pickerEmoji} ${cfg.pickerTitle}</strong><br>` +
      `<em>${cfg.pickerSub}</em>` +
      _buildHolidayScenariosGrid(styleCode),
  );
  setOpts([
    { l: "✍️ Свой сценарий", action: "onCustomStyle()" },
    { l: "← Другой стиль", action: "goBackToStyles()", back: true },
  ]);
}
window.showHolidayScenarioPicker = showHolidayScenarioPicker;

function _holidayProceedToUpload(styleCode, scenario, variantKey) {
  const cfg = HOLIDAY_SCENARIO_MAP.get(styleCode);
  if (!cfg) return;
  const variant =
    variantKey === "a" && scenario.variantA
      ? scenario.variantA
      : variantKey === "b" && scenario.variantB
        ? scenario.variantB
        : null;
  const desc = variant?.shortDesc || scenario.desc;
  const prompt = variant?.prompt || scenario.promptOverride;
  const variantLabel = variant ? ` · ${variant.icon} ${variant.label}` : "";
  const userBubble = variant ? `${variant.icon} ${variant.label}` : "";

  chatState.style = {
    ...chatState.style,
    icon: scenario.icon,
    name: `${cfg.pickerTitle} · ${scenario.name}${variantLabel}`,
    desc,
    promptOverride: prompt,
  };
  chatState.holidayStyleCode = styleCode;
  chatState.holidayScenario = scenario.code;
  chatState.holidayVariant = variantKey || "";
  if (userBubble) addMsg("user", userBubble);
  showTyping();
  setTimeout(() => {
    hideTyping();
    addMsg(
      "bot",
      `<strong>${scenario.icon} ${scenario.name}${variantLabel}</strong><br>` +
        `<em>${desc}</em>`,
    );
    addMsg(
      "bot",
      `Прикрепи <strong>${cfg.uploadHint}</strong> 👇<br>` +
        `<em>${cfg.uploadSub}</em>`,
    );
    showUpload();
    setOpts([
      {
        l: "← Другой сценарий",
        action: `showHolidayScenarioPicker('${styleCode}')`,
        back: true,
      },
      { l: "← Другой стиль", action: "goBackToStyles()", back: true },
    ]);
  }, 280);
}

window.onHolidayScenarioPick = function (styleCode, scenarioCode) {
  const cfg = HOLIDAY_SCENARIO_MAP.get(styleCode);
  if (!cfg) return;
  const scenario = cfg.scenarios.find((s) => s.code === scenarioCode);
  if (!scenario) return;
  hideOpts();
  if (_holidayScenarioSupportsVariantChoice(scenario)) {
    addMsg("user", `${scenario.icon} ${scenario.name}`);
    addMsg(
      "bot",
      `<strong>${scenario.icon} ${scenario.name}</strong><br>` +
        `<em>Выбери вариант:</em>` +
        _buildHolidayVariantGrid(styleCode, scenarioCode),
    );
    setOpts([
      {
        l: "← Другой сценарий",
        action: `showHolidayScenarioPicker('${styleCode}')`,
        back: true,
      },
      { l: "← Другой стиль", action: "goBackToStyles()", back: true },
    ]);
    return;
  }
  addMsg("user", `${scenario.icon} ${scenario.name}`);
  _holidayProceedToUpload(styleCode, scenario, null);
};

window.onHolidayVariantPick = function (styleCode, scenarioCode, variantKey) {
  const cfg = HOLIDAY_SCENARIO_MAP.get(styleCode);
  if (!cfg) return;
  const scenario = cfg.scenarios.find((s) => s.code === scenarioCode);
  if (!scenario) return;
  if (variantKey !== "a" && variantKey !== "b") return;
  hideOpts();
  _holidayProceedToUpload(styleCode, scenario, variantKey);
};

/* ── Russia Day (12 June) — 6 summer scenarios ─────────────────────────── */

const _RD_NO_TEXT =
  " Important: the image must contain absolutely no text, captions, dates, " +
  "numbers, slogans, banners with letters, watermarks, logos, brand marks, " +
  "engraved inscriptions or any written characters of any kind anywhere in " +
  "the frame. The result must be purely photographic, with no typography " +
  "or graphic overlays.";

// Identity lock — mirrors the bot-side ``data.styles.IDENTITY_LOCK`` (see
// the 4-block structure documented there). Site-side prompts go to the bot
// as ``prompt_override`` and bypass the bot's own seed, so the website MUST
// carry the same forensic / anti-beautify framing or website orders are
// generated with a weaker prompt than Telegram orders.
const _RD_IDENTITY =
  " IDENTITY LOCK (highest priority). The face(s) in the attached " +
  "reference photo(s) are the GROUND TRUTH and must be reproduced exactly " +
  'as shown. Treat the reference as a forensic source, not as a "before" ' +
  "photo to improve. Do NOT re-derive, re-imagine, idealise, symmetrise, " +
  "beautify, slim, widen, age-down or stylise the face — copy it. " +
  "Preserve EXACTLY from the reference: bone structure, facial proportions, " +
  "jawline width and angle, chin point and chin shape, cheekbone position " +
  "and definition, eye colour and eye shape (distance between eyes, eyelid " +
  "fold, lash line), nose bridge length and width, nostril shape, lip " +
  "shape and natural lip volume, philtrum, ear shape and position, eyebrow " +
  "shape and density, hairline, base hairstyle, skin tone, and ALL unique " +
  "marks (moles, freckles, beauty marks, scars, dimples, micro-asymmetries). " +
  "Keep the apparent age and gender presentation from the reference. " +
  "Face shape must match the reference 1:1 — slim and angular if the " +
  "reference is slim and angular, soft if the reference is soft. Do not " +
  "inflate cheeks, do not widen the jawline, do not round the chin, do " +
  "not add weight or puffiness, do not enlarge eyes, do not reshape the " +
  "nose or lips, do not whiten teeth, do not add make-up that is not on " +
  "the reference, do not change ethnicity. " +
  "Render skin with natural fine texture: visible pores, micro-shadow, " +
  "subtle micro-imperfections — no airbrushing, no plastic look, no doll " +
  "skin, no wax-figure surface. Face is razor-sharp as if shot on an 85mm " +
  "prime at f/2.0 — crisp eyelashes, crisp brow hair, sharp iris detail " +
  "with clean catchlights, crisp face-framing hair strands.";

// Tech tail — bakes in the SCENE_FIDELITY guard (mirrors
// ``data.styles.SCENE_FIDELITY``) before output specs and beauty standard
// so that every existing scene template (\_RD_*, \_FS_*) automatically
// picks up phantom-additions / extra-limbs / rendered-text suppression
// without changing each scene string individually.
const _RD_TECH =
  " Scene fidelity: only the subject(s) shown in the reference(s) appear " +
  "in the frame. Anatomically correct hands — five fingers per hand, " +
  "natural finger length, no fused or doubled fingers. One head per " +
  "person, two arms per person, two legs per person. No phantom extra " +
  "people, no body-double of the subject, no duplicated limbs, no melted " +
  "or floating objects, no accessories the scene description did not call " +
  "for, no rendered text, captions, dates, slogans, logos, watermarks or " +
  "written characters anywhere in the frame. " +
  "Output: photo-realistic, razor-sharp focus on the face, natural fine " +
  "skin texture (visible pores), accurate anatomy, premium magazine " +
  "quality, vertical 3:4 framing, 2K resolution. Beauty standard: " +
  "contemporary editorial natural beauty — magazine-grade but human, no " +
  "CGI plastic look, no anime eyes, no Instagram filter glow, no FaceTune " +
  "smoothing, no airbrushed wax-figure skin.";

const _RD_TRICOLOR_RIBBON =
  "Photorealistic editorial portrait of the EXACT person shown in the " +
  "attached reference photo(s). Festive contemporary summer portrait for the " +
  "Russia Day public holiday in mid-June. Wardrobe: smart everyday summer " +
  "clothing in a clean white, soft cream or light blue tone — for women a " +
  "tailored knee-length dress, an airy linen blouse with a graceful skirt, " +
  "or a delicate silk top; for men a crisp white or pale-blue shirt with " +
  "neat trousers. Pinned to the chest: one tasteful narrow ribbon striped " +
  "in three horizontal bands of white, blue and red — the Russian tricolour, " +
  "in that exact top-to-bottom order, no other letters or symbols on it. " +
  "Setting: a sunlit blooming summer garden or a soft pastel terrace in " +
  "warm afternoon light, gentle creamy bokeh of green leaves and small " +
  "white wildflowers behind the subject. " +
  "Pose: upright, relaxed and proud, gentle warm smile, looking softly at " +
  "the camera. Mood: bright, hopeful, summery, festive but understated. " +
  "Palette: clean ivory white, soft sky blue, warm crimson red, sunlit " +
  "green, golden afternoon light." +
  _RD_IDENTITY +
  _RD_NO_TEXT +
  _RD_TECH;

const _RD_TRICOLOR_BOUQUET =
  "Photorealistic editorial portrait of the EXACT person shown in the " +
  "attached reference photo(s). Festive contemporary summer portrait for the " +
  "Russia Day public holiday in mid-June. Wardrobe: smart everyday summer " +
  "clothing in a clean white, soft cream or light blue tone — strictly " +
  "civilian, no uniform of any kind. The person holds a tidy hand-tied " +
  "bouquet of summer wildflowers arranged in three soft colours: white " +
  "field daisies (chamomile), pale blue cornflowers, and small red poppies " +
  "or carnations, gathered with a thin natural twine ribbon — three colours " +
  "echoing a tricolour without any flag itself in the frame. " +
  "Setting: a sunlit blooming summer garden or a soft pastel terrace in " +
  "warm afternoon light, gentle creamy bokeh of green leaves behind the " +
  "subject. " +
  "Pose: upright, relaxed and proud, gentle warm smile, looking softly at " +
  "the camera. Mood: bright, hopeful, summery, festive but understated. " +
  "Palette: clean ivory white, soft sky blue, warm crimson red, sunlit " +
  "green, golden afternoon light." +
  _RD_IDENTITY +
  _RD_NO_TEXT +
  _RD_TECH;

const _RD_RED_SQUARE =
  "Photorealistic editorial portrait of the EXACT person shown in the " +
  "attached reference photo(s). Festive contemporary summer portrait on the " +
  "wide cobblestone expanse of Red Square in Moscow on a clear sunny " +
  "mid-June day. Behind to the left rises the red-brick Kremlin clock tower " +
  "with its crowned star and tented roof; behind to the right rise the " +
  "colourful onion domes of Saint Basil\u2019s Cathedral, painted red, " +
  "blue, green and gold. " +
  "Wardrobe: smart everyday summer civilian clothing — strictly NO uniform. " +
  "For women a clean white or light-blue tailored summer dress, a linen " +
  "blouse with a graceful skirt, or a delicate silk top; for men a crisp " +
  "white or pale-blue shirt with neat trousers, sleeves lightly rolled. A " +
  "small narrow tricolour ribbon (white-blue-red, top-to-bottom) is pinned " +
  "to the chest. " +
  "Light: warm late-morning golden sunlight, long soft shadows, clear " +
  "cobalt-blue sky with a few light clouds. " +
  "Pose: upright, relaxed and proud, gentle warm smile, looking softly at " +
  "the camera. Mood: dignified summer celebration, bright and hopeful. " +
  "Palette: ivory white, sky blue, warm crimson red, terracotta brick, " +
  "cobalt blue." +
  _RD_IDENTITY +
  _RD_NO_TEXT +
  _RD_TECH;

const _RD_SPARROW_HILLS =
  "Photorealistic editorial portrait of the EXACT person shown in the " +
  "attached reference photo(s). Festive summer portrait at the Sparrow Hills " +
  "observation deck in Moscow in mid-June, late afternoon. The wide " +
  "cityscape of central Moscow stretches softly out of focus behind the " +
  "subject — green tree canopies, the river bend, distant high-rises and " +
  "Stalin-era spires in a gentle summer haze. " +
  "Wardrobe: relaxed smart-casual summer civilian clothing — a clean white " +
  "or pastel-blue blouse with a graceful skirt, or a soft linen shirt with " +
  "neat trousers. A small narrow tricolour ribbon (white-blue-red) is " +
  "pinned to the chest. " +
  "Light: warm golden-hour sunlight from the side, gentle catchlights in " +
  "the eyes, mild summer breeze in the hair. " +
  "Pose: leaning slightly against the granite balustrade, half-turned to " +
  "the camera with a calm contented smile. " +
  "Mood: open, hopeful, free, summer celebration. " +
  "Palette: ivory white, soft sky blue, warm gold, hazy summer green." +
  _RD_IDENTITY +
  _RD_NO_TEXT +
  _RD_TECH;

const _RD_MOSKVA_RIVER =
  "Photorealistic editorial portrait of the EXACT person shown in the " +
  "attached reference photo(s). Festive summer portrait on the Moskva river " +
  "granite embankment in central Moscow at golden hour on a calm mid-June " +
  "evening. The river surface glints in the warm sunset light, and the " +
  "silhouette of the Kremlin towers or a graceful bridge sits softly out of " +
  "focus far behind the subject in a gentle summery haze. " +
  "Wardrobe: an elegant summer dress in white, soft cream or light blue, or " +
  "a delicate linen blouse with a flowing skirt; for men a crisp white shirt " +
  "with smart trousers, optional thin tricolour pocket-square (white-blue-red " +
  "bands) as a discreet accent. " +
  "Light: warm low golden sunset, soft long shadows, calm pastel sky " +
  "shifting from amber to soft rose. " +
  "Pose: leaning gently on the granite parapet, looking softly toward the " +
  "camera, hair lightly stirred by the river breeze. " +
  "Mood: lyrical, romantic, contemplative summer celebration. " +
  "Palette: warm gold, soft amber, cobalt blue, dusty rose." +
  _RD_IDENTITY +
  _RD_NO_TEXT +
  _RD_TECH;

const _RD_SUMMER_PARK =
  "Photorealistic editorial portrait of the EXACT person shown in the " +
  "attached reference photo(s). Festive summer portrait inside a sunlit " +
  "city park during a Russia Day open-air celebration in mid-June. " +
  "Background: green tree canopies, soft creamy bokeh of festive crowd far " +
  "behind, a few small white tricolour-themed flag pennants strung between " +
  "trees as out-of-focus decoration (no letters, no logos, just colour " +
  "bands). " +
  "Wardrobe: smart-casual summer civilian clothing — a clean white or " +
  "light-blue summer dress for women, a pale-blue shirt and neat trousers " +
  "for men. A small narrow tricolour ribbon (white-blue-red) is pinned to " +
  "the chest. " +
  "Light: bright dappled summer sunlight filtered through leaves, warm " +
  "golden tones, gentle catchlights in the eyes. " +
  "Pose: relaxed, lightly leaning against a tree or a low wooden fence, " +
  "natural smile glancing toward the camera. " +
  "Mood: warm, joyful, festive, summery. " +
  "Palette: ivory white, soft sky blue, warm crimson, sunlit green, golden " +
  "summer light." +
  _RD_IDENTITY +
  _RD_NO_TEXT +
  _RD_TECH;

const _RD_NEVA =
  "Photorealistic editorial portrait of the EXACT person shown in the " +
  "attached reference photo(s). Festive summer portrait on a granite " +
  "embankment of the Neva river in central Saint Petersburg during the " +
  "white-nights season in mid-June, soft pre-evening light. Background: an " +
  "out-of-focus arched bascule bridge or the pastel facade of a classic " +
  "embankment palace, with a calm pearl-coloured sky and gentle haze over " +
  "the water. " +
  "Wardrobe: an elegant summer dress in white, soft cream or light blue, or " +
  "a delicate linen blouse with a graceful skirt; for men a crisp white " +
  "shirt with smart trousers and a thin tricolour pocket-square as a " +
  "tasteful accent. " +
  "Light: soft pearl-pink northern white-nights light, gentle long shadows, " +
  "calm pastel palette. " +
  "Pose: leaning gently on the granite parapet, half-turned to the camera, " +
  "calm warm smile, hair lightly stirred by the river breeze. " +
  "Mood: lyrical, classical, dignified, summery celebration. " +
  "Palette: pearl white, dusty rose, soft sky blue, warm amber." +
  _RD_IDENTITY +
  _RD_NO_TEXT +
  _RD_TECH;

const RUSSIA_DAY_SCENARIOS = [
  {
    code: "rd_tricolor",
    icon: "🎀",
    name: "Триколор-открытка",
    desc: "Праздничный летний портрет с триколором",
    promptOverride: _RD_TRICOLOR_RIBBON,
    variantA: {
      key: "a",
      icon: "🎀",
      label: "Лента-триколор",
      shortDesc: "Узкая лента бело-сине-красного на груди",
      prompt: _RD_TRICOLOR_RIBBON,
    },
    variantB: {
      key: "b",
      icon: "💐",
      label: "Букет полевых цветов",
      shortDesc: "Ромашки, васильки и маки — три цвета без флага",
      prompt: _RD_TRICOLOR_BOUQUET,
    },
  },
  {
    code: "rd_red_square",
    icon: "🇷🇺",
    name: "Красная площадь летом",
    desc: "Летний дневной портрет, Кремль и Собор за спиной",
    promptOverride: _RD_RED_SQUARE,
  },
  {
    code: "rd_sparrow_hills",
    icon: "🌆",
    name: "Воробьёвы горы",
    desc: "Обзорная площадка, панорама Москвы в летней дымке",
    promptOverride: _RD_SPARROW_HILLS,
  },
  {
    code: "rd_moskva_river",
    icon: "🌅",
    name: "Москва-река на закате",
    desc: "Лиричный портрет на гранитной набережной в золотой час",
    promptOverride: _RD_MOSKVA_RIVER,
  },
  {
    code: "rd_summer_park",
    icon: "🌳",
    name: "В летнем парке",
    desc: "Городской парк с праздничной атмосферой и дымкой листвы",
    promptOverride: _RD_SUMMER_PARK,
  },
  {
    code: "rd_neva",
    icon: "🌉",
    name: "Питер · Нева",
    desc: "Набережная Невы в белые ночи, дымка и мост вдали",
    promptOverride: _RD_NEVA,
  },
];

HOLIDAY_STYLE_CODES.add("russia_day");
HOLIDAY_SCENARIO_MAP.set("russia_day", {
  styleCode: "russia_day",
  pickerEmoji: "🎀",
  pickerTitle: "12 июня · День России",
  pickerSub:
    "Выбери сценарий — AI оденет тебя в нарядный летний образ с дискретным акцентом триколора и создаст праздничный портрет:",
  uploadHint: "1–3 своих фото",
  uploadSub:
    "Лицо крупно, дневной свет, без очков и масок. AI подберёт нарядный летний образ и поместит в выбранную сцену.",
  scenarios: RUSSIA_DAY_SCENARIOS,
});

/* ── Family Photosets — 6 cozy multi-face scenarios ─────────────────────
   Multi-face identity guard sits in the LEAD: Gemini Flash Image / Nano
   Banana tends to silently blend faces across reference photos when more
   than one person is involved, so we explicitly demand "render every
   reference person as a CLEARLY DISTINCT individual" up front.            */

// Multi-face lead — mirrors the bot-side ``data.family_scenarios._FAMILY_LEAD``.
// Adds the anti-bloat / anti-beautify clauses on top of the anti-blend guard
// so website family orders match Telegram family orders in strength.
const _FS_LEAD =
  "IDENTITY LOCK (highest priority) — MULTI-FACE. The attached reference " +
  "photos show TWO OR MORE different people (a family — a couple, parents " +
  "and children, siblings, or a multi-generation group). These faces are " +
  "the GROUND TRUTH and must be reproduced exactly. Treat the references " +
  'as a forensic source, not as "before" photos to improve. Do NOT ' +
  "re-derive, idealise, symmetrise, beautify, slim, widen, age-down or " +
  "stylise any face — copy each one. " +
  "Render every reference person as a CLEARLY DISTINCT individual: each " +
  "person keeps their own EXACT face, bone structure, facial proportions, " +
  "eye colour and shape, nose, lips, jawline, cheekbone definition, " +
  "hairline, skin tone, hair colour and base hairstyle, age and gender " +
  "presentation, plus every unique mark (moles, freckles, scars, dimples). " +
  "Do NOT blend faces between people, do NOT mix features, do NOT invent " +
  "new people, do NOT duplicate one face onto another body, do NOT " +
  "replace any reference person with a generic stock face. Each person " +
  "must look like THEMSELVES. Maintain the relative apparent ages: " +
  "children stay children, adults stay adults — preserve the approximate " +
  "age gap shown in the references. " +
  "For EVERY person: face shape matches their own reference 1:1 — slim " +
  "and angular if their reference is slim, soft if soft. Do not inflate " +
  "cheeks, do not widen the jawline, do not round the chin, do not add " +
  "weight or puffiness to anyone, do not enlarge eyes, do not reshape " +
  "noses or lips, do not whiten teeth, do not add make-up that is not on " +
  "the references, do not change ethnicity. " +
  "Render skin with natural fine texture for every person — visible " +
  "pores, micro-imperfections, no airbrushing, no plastic or doll-like " +
  "surface. Compose all people in the frame with comfortable spacing — " +
  "natural overlapping is fine, but every face must remain fully visible, " +
  "in sharp focus and unobstructed. ";

const _FS_NO_TEXT = _RD_NO_TEXT;
const _FS_TECH = _RD_TECH;
// Identity is already fully baked into _FS_LEAD for the family scenes —
// kept as an empty string here so the existing ``_FS_X + ... + _FS_IDENTITY``
// concatenation pattern stays untouched without adding duplicate clauses.
const _FS_IDENTITY = "";

const _FS_WINDOW =
  _FS_LEAD +
  "Cozy lifestyle family portrait inside a bright modern home, mid-morning. " +
  "Setting: a sunlit living room with a large window casting soft warm " +
  "daylight, neutral cream and beige interior, a low linen sofa or wooden " +
  "windowsill seating area, a few plants and a soft throw blanket. " +
  "Wardrobe: coordinated relaxed casual outfits in a warm neutral palette " +
  "(cream, beige, soft white, warm grey, dusty terracotta) — knit " +
  "sweaters, linen shirts, simple cotton dresses; no busy logos. " +
  "Pose: the family gathered together by the window — adults seated or " +
  "leaning, children close, with a relaxed natural arrangement; gentle " +
  "smiles or shared looks, a candid moment rather than a stiff line-up. " +
  "Light: soft directional daylight from the side, gentle catchlights in " +
  "the eyes, warm shadows across the floor. " +
  "Mood: warm, calm, lovingly domestic. " +
  "Palette: cream, soft beige, warm white, pale terracotta, golden daylight." +
  _FS_IDENTITY +
  _FS_NO_TEXT +
  _FS_TECH;

const _FS_FIREPLACE =
  _FS_LEAD +
  "Cozy winter family portrait by a crackling fireplace in the evening. " +
  "Setting: a warm living room with a stone or brick fireplace, soft " +
  "amber firelight, a few unlit pillar candles on the mantel, a tartan or " +
  "knitted throw blanket draped on a sofa, a small evergreen branch or " +
  "soft seasonal decor (no logos, no text). " +
  "Wardrobe: coordinated cozy winter outfits — chunky knit sweaters, " +
  "flannel shirts, warm cardigans in deep red, forest green, cream and " +
  "warm grey; barefoot or in soft socks. " +
  "Pose: the family gathered together on the rug or sofa near the fire, " +
  "leaning into each other naturally, adults with arms around children, " +
  "warm smiles or quiet looks; mugs of hot drinks optional. " +
  "Light: amber firelight as the key, soft tungsten lamp fill, deep " +
  "comfortable shadows in the rest of the room. " +
  "Mood: warm, intimate, hygge, lovingly domestic. " +
  "Palette: warm amber, deep red, forest green, cream, soft brown." +
  _FS_IDENTITY +
  _FS_NO_TEXT +
  _FS_TECH;

const _FS_SPRING_PARK =
  _FS_LEAD +
  "Lifestyle family portrait on a walk through a city park during a " +
  "bright spring afternoon in late May. Setting: a tree-lined alley " +
  "among blossoming apple, cherry or lilac trees in full bloom, a few " +
  "scattered fallen petals on the path, soft creamy bokeh of fresh " +
  "green spring foliage and pastel blossoms behind. " +
  "Wardrobe: coordinated spring casual outfits — light knits, soft " +
  "trench coats or denim jackets, simple cotton dresses, light " +
  "scarves; warm pastel palette (cream, soft pink, sky blue, mint, " +
  "dusty rose), no heavy winter clothing, no fur or thick wool. " +
  "Pose: walking together hand-in-hand, sitting on a wooden park " +
  "bench in a natural cluster, or gently leaning under blooming " +
  "branches — playful, candid, warmly connected; gentle smiles, a " +
  "moment of laughter is welcome. " +
  "Light: warm afternoon spring sunlight from the side, soft long " +
  "shadows, gentle dappled light filtering through the blossoms. " +
  "Mood: fresh, hopeful, warm, family-album, springtime. " +
  "Palette: pale pink, soft cream, fresh green, sky blue, warm gold." +
  _FS_IDENTITY +
  _FS_NO_TEXT +
  _FS_TECH;

const _FS_DACHA =
  _FS_LEAD +
  "Lifestyle family portrait at a wooden country dacha veranda on a sunny " +
  "summer afternoon. Setting: a wooden cottage porch or garden table, an " +
  "old apple tree or sunlit garden in soft creamy bokeh behind, a wicker " +
  "basket of fresh fruit or wildflowers, a checked tablecloth, gentle " +
  "summer breeze through the leaves. " +
  "Wardrobe: relaxed summer countryside outfits — light linen dresses, " +
  "loose cotton shirts, straw hats, simple sandals, soft pastel and ivory " +
  "tones with optional warm accents. " +
  "Pose: the family gathered around the wooden table or seated on the " +
  "veranda steps — natural laughter, children running or playing, adults " +
  "leaning together; a candid mid-moment, not a stiff line-up. " +
  "Light: warm dappled summer sunlight filtering through leaves, gentle " +
  "long shadows, golden tones. " +
  "Mood: nostalgic summer, warm, joyful, calm Russian countryside. " +
  "Palette: ivory white, warm cream, sunlit green, soft amber, dusty rose." +
  _FS_IDENTITY +
  _FS_NO_TEXT +
  _FS_TECH;

const _FS_STUDIO =
  _FS_LEAD +
  "Classic clean family studio portrait. Setting: a seamless soft-white " +
  "or warm off-white studio backdrop, no clutter, no props except a " +
  "simple wooden bench or low cube the children can sit on. " +
  "Wardrobe: coordinated smart-casual outfits in a clean neutral palette " +
  "— white, ivory, soft grey, gentle beige, with optional muted accents " +
  "(dusty blue, soft pink); minimal jewellery, no busy patterns or logos. " +
  "Pose: the family arranged together in a natural cluster, adults " +
  "behind or seated, children in front or held; gentle warm smiles or " +
  "shared glances, comfortable spacing — not a stiff school line-up. " +
  "Light: large soft-box key with gentle fill opposite, clean white " +
  "catchlights in every set of eyes, no harsh shadows on faces, neutral " +
  "white-balance. " +
  "Mood: timeless, premium, gallery-worthy, family-album classic. " +
  "Palette: clean white, ivory, soft grey, muted neutrals." +
  _FS_IDENTITY +
  _FS_NO_TEXT +
  _FS_TECH;

const _FS_TABLE_NY =
  _FS_LEAD +
  "Festive family portrait around a beautifully laid New Year holiday " +
  "table in a warm dining room. Setting: a wooden or linen-covered table " +
  "with festive plates, glass goblets, small candles, sprigs of pine and " +
  "red berries; a softly out-of-focus decorated evergreen tree with warm " +
  "fairy lights in the background (no letters or text on any decoration). " +
  "Wardrobe: coordinated dressy holiday outfits — soft red, deep green, " +
  "ivory white, warm gold accents; knit cardigans for children, smart " +
  "shirts and dresses for adults. " +
  "Pose: the whole family gathered around the table, leaning slightly " +
  "toward each other, soft warm smiles, a moment of toast or shared " +
  "laughter; everyone looking warmly at the camera or at each other. " +
  "Light: warm tungsten and candlelight as keys, gentle catchlights, " +
  "soft amber shadows, fairy-light bokeh. " +
  "Mood: festive, intimate, family New Year, warmly nostalgic. " +
  "Palette: warm amber, deep red, forest green, ivory, soft gold." +
  _FS_IDENTITY +
  _FS_NO_TEXT +
  _FS_TECH;

const _FS_TABLE_BIRTHDAY =
  _FS_LEAD +
  "Festive family portrait around a beautifully decorated birthday table " +
  "in a bright cheerful dining room. Setting: a wooden or pastel-cloth " +
  "table with a frosted layered birthday cake (lit candles, no letters or " +
  "names on the cake), small plates of pastries and fruit, soft pastel " +
  "balloons and a light paper-garland strung across the wall behind (no " +
  "letters or text on the decorations). " +
  "Wardrobe: coordinated bright cheerful outfits in soft pastel and " +
  "ivory tones — pale pink, sky blue, mint, cream, with optional warm " +
  "accents; smart-casual but lively. " +
  "Pose: the whole family gathered around the cake, leaning in toward " +
  "the birthday person, big warm smiles or a moment of shared laughter; " +
  "candle-lighting moment is welcome. " +
  "Light: bright warm daylight or soft warm tungsten, gentle catchlights " +
  "in every pair of eyes, soft pastel shadows. " +
  "Mood: joyful, bright, family celebration, lovingly festive. " +
  "Palette: pale pink, sky blue, mint, ivory cream, warm amber accents." +
  _FS_IDENTITY +
  _FS_NO_TEXT +
  _FS_TECH;

const FAMILY_SCENARIOS = [
  {
    code: "fs_window",
    icon: "🪟",
    name: "Дома у окна",
    desc: "Светлая гостиная, мягкий дневной свет от большого окна",
    promptOverride: _FS_WINDOW,
  },
  {
    code: "fs_fireplace",
    icon: "🔥",
    name: "Зимний вечер у камина",
    desc: "Тёплый плед, треск огня, уютная зимняя гостиная",
    promptOverride: _FS_FIREPLACE,
  },
  {
    code: "fs_spring_park",
    icon: "🌸",
    name: "Цветущий парк",
    desc: "Прогулка среди яблоневого и вишнёвого цвета в мае",
    promptOverride: _FS_SPRING_PARK,
  },
  {
    code: "fs_dacha",
    icon: "🏡",
    name: "Лето на даче",
    desc: "Деревянная веранда, сад, тёплый солнечный полдень",
    promptOverride: _FS_DACHA,
  },
  {
    code: "fs_studio",
    icon: "📸",
    name: "Студия на белом",
    desc: "Классический студийный кадр на белом фоне",
    promptOverride: _FS_STUDIO,
  },
  {
    code: "fs_holiday_table",
    icon: "🥂",
    name: "Праздничный стол",
    desc: "Семья за праздничным столом — Новый Год или День рождения",
    promptOverride: _FS_TABLE_NY,
    variantA: {
      key: "a",
      icon: "🎄",
      label: "Новый Год",
      shortDesc: "Стол с ёлкой, гирляндой и фейри-лайтами",
      prompt: _FS_TABLE_NY,
    },
    variantB: {
      key: "b",
      icon: "🎂",
      label: "День рождения",
      shortDesc: "Стол с тортом и свечами, пастельная гирлянда",
      prompt: _FS_TABLE_BIRTHDAY,
    },
  },
];

HOLIDAY_STYLE_CODES.add("family_set");
HOLIDAY_SCENARIO_MAP.set("family_set", {
  styleCode: "family_set",
  pickerEmoji: "🏡",
  pickerTitle: "Семейные фотосеты",
  pickerSub:
    "Семейный фотосет на 2–5 человек. Выбери сценарий — AI соберёт всех ваших близких в выбранную сцену с сохранением каждого лица отдельно:",
  uploadHint: "2–6 фото",
  uploadSub:
    "Лучше всего — отдельные чёткие портреты каждого члена семьи (лицо крупно, дневной свет, без очков). AI узнает каждое лицо и поместит всех в выбранную сцену.",
  scenarios: FAMILY_SCENARIOS,
});

/* ── Funny / meme / film-trope photo-set — pilot scaffold ────────────────
   Lighthearted but tasteful category. The detailed prompts live on the bot
   side (data/funny_scenarios.py); the website just needs the IDs/labels
   so the chat picker can render scenario buttons and forward the choice
   to the backend, where the matching prompt is built.
   The roster is intentionally short for v1 — final copy + extra scenarios
   land in the next iteration with the product owner.                       */
const FUNNY_SCENARIOS = [
  {
    code: "office_hero",
    icon: "💼",
    name: "Гений офиса 2006",
    shortDesc: "Стоишь на столе, коллеги в эйфории, в воздухе падают купюры.",
  },
  {
    code: "film_hero",
    icon: "💥",
    name: "Уходит от взрыва",
    shortDesc: "Классика боевиков — кадр с оранжевым взрывом за спиной.",
  },
  {
    code: "tricolour_film",
    icon: "🎞️",
    name: "Белый · Синий · Красный",
    shortDesc: "Дань трилогии Кесьлёвского — европейское кино, тон-в-тон.",
  },
];

HOLIDAY_STYLE_CODES.add("funny_set");
HOLIDAY_SCENARIO_MAP.set("funny_set", {
  styleCode: "funny_set",
  pickerEmoji: "😂",
  pickerTitle: "Кино, мемы и приколы",
  pickerSub:
    "Лёгкий смешной фотосет — без кринжа и косплея. AI собирает образ под выбранную сцену, лицо и стиль остаются твоими:",
  uploadHint: "1–3 своих фото",
  uploadSub:
    "Лицо крупно, дневной свет, без жёстких фильтров — иначе AI может промахнуться по образу.",
  scenarios: FUNNY_SCENARIOS,
});

/* ════════════════════════════════════════════
   PAPERCLIP — attach photos any time
════════════════════════════════════════════ */
window.openAttachMenu = function () {
  const input = document.getElementById("chatAttachInput");
  if (input) input.click();
};

window.onAttachFiles = async function (fileList) {
  const files = Array.from(fileList || []).filter(
    (f) => f && f.type && f.type.startsWith("image/"),
  );
  if (!files.length) return;

  // If an order already exists — push photos straight to it.
  if (chatState.orderKey && chatState.sessionToken) {
    addMsg("user", `📎 ${files.length} фото`);
    showTyping();
    try {
      const fd = new FormData();
      fd.append("order_key", chatState.orderKey);
      fd.append("session_token", chatState.sessionToken);
      files.forEach((f, i) =>
        fd.append("photos", f, f.name || `photo_${i + 1}.jpg`),
      );
      const resp = await fetch(`${API_BASE}/api/orders/photos`, {
        method: "POST",
        body: fd,
      });
      hideTyping();
      if (!resp.ok) throw new Error(`status ${resp.status}`);
      addMsg(
        "bot",
        `✅ Фото получены ассистентом (заказ <code>${chatState.orderKey}</code>). ` +
          `Результат придёт сюда.`,
      );
    } catch (err) {
      hideTyping();
      console.warn("Attach upload failed:", err);
      addMsg(
        "bot",
        `⚠️ Не получилось загрузить. Попробуй ещё раз или открой бота:<br>` +
          `<a href="${BOT_URL}" target="_blank" class="chat-link">→ @neiro_whodg_bot</a>`,
      );
    }
    return;
  }

  // No order yet — stash photos for the next submission (max 3).
  if (!Array.isArray(chatState.photos)) chatState.photos = [];
  let added = 0;
  for (const f of files) {
    if (chatState.photos.length >= 3) break;
    chatState.photos.push(f);
    added++;
  }
  if (!added) {
    addMsg("bot", "ℹ️ Уже выбрано 3 фото — это максимум для одного заказа.");
    return;
  }
  addMsg("user", `📎 ${added} фото прикреплено`);
  // If upload zone is visible, sync it. Otherwise, just confirm.
  const area = document.getElementById("chatUploadArea");
  if (area && area.style.display !== "none") {
    if (typeof renderPreviews === "function") renderPreviews();
    addMsg(
      "bot",
      `Фото добавлены к выбору. Нажми <strong>Продолжить</strong>, когда будешь готов.`,
    );
  } else {
    addMsg(
      "bot",
      `Фото сохранены. Они уйдут вместе со следующим заказом. ` +
        `Всего в очереди: <strong>${chatState.photos.length}</strong>.`,
    );
  }
};

const PIECE_PRICES = [
  { count: 1, price: 99, label: "1 фото", note: "99 ₽/шт" },
  { count: 2, price: 150, label: "2 фото", note: "75 ₽/шт" },
  { count: 3, price: 179, label: "3 фото", note: "59 ₽/шт · мини-сет" },
  { count: 5, price: 290, label: "5 фото", note: "58 ₽/шт · выгоднее" },
  { count: 10, price: 500, label: "10 фото", note: "50 ₽/шт · лучшая цена" },
];

const PACKAGES = [
  {
    code: "starter",
    title: "Старт",
    count: 3,
    price: 179,
    per: 59,
    label: "⭐ Старт",
  },
  {
    code: "popular",
    title: "Популярный",
    count: 6,
    price: 329,
    per: 54,
    label: "🔥 Популярный",
  },
  {
    code: "premium",
    title: "Премиум",
    count: 12,
    price: 549,
    per: 45,
    label: "👑 Премиум",
  },
];

/* ══════════════════════════════════════════
   RAIN (only on HERO — auto-pauses when scrolled away)
══════════════════════════════════════════ */
function initRain() {
  const canvas = document.getElementById("rainCanvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const hero = document.getElementById("hero");

  const ANGLE = 18;
  const COLORS = [
    "rgba(232,99,26,",
    "rgba(240,160,48,",
    "rgba(200,146,42,",
    "rgba(255,120,40,",
    "rgba(210,80,20,",
  ];
  let W = 0,
    H = 0;
  const drops = [];
  let running = true;

  function resize() {
    W = canvas.width = window.innerWidth;
    H = canvas.height = window.innerHeight;
    // Keep canvas pinned to hero size as well
    if (hero) canvas.style.height = hero.offsetHeight + "px";
  }
  resize();
  window.addEventListener("resize", resize, { passive: true });

  function rand(a, b) {
    return a + Math.random() * (b - a);
  }
  function makeDrop() {
    const len = rand(50, 180);
    const speed = rand(4.5, 11);
    // Slightly more visible than before but still subtle
    const alpha = rand(0.12, 0.32);
    const color = COLORS[Math.floor(Math.random() * COLORS.length)];
    const rad = (ANGLE * Math.PI) / 180;
    return {
      x: rand(-200, W + 200),
      y: rand(-H, 0),
      len,
      dx: Math.sin(rad) * speed,
      dy: Math.cos(rad) * speed,
      alpha,
      color,
    };
  }

  const COUNT = Math.min(
    110,
    Math.floor((window.innerWidth * window.innerHeight) / 11000),
  );
  for (let i = 0; i < COUNT; i++) {
    const d = makeDrop();
    d.y = rand(-H, H);
    drops.push(d);
  }

  const RAD = (ANGLE * Math.PI) / 180;
  function draw() {
    if (!running) {
      requestAnimationFrame(draw);
      return;
    }
    ctx.clearRect(0, 0, W, H);
    for (const d of drops) {
      ctx.beginPath();
      ctx.moveTo(d.x, d.y);
      ctx.lineTo(d.x - Math.sin(RAD) * d.len, d.y - Math.cos(RAD) * d.len);
      ctx.strokeStyle = d.color + d.alpha + ")";
      ctx.lineWidth = rand(0.6, 1.6);
      ctx.stroke();
      d.x += d.dx;
      d.y += d.dy;
      if (d.y - d.len > H || d.x > W + 200) {
        Object.assign(d, makeDrop());
        d.y = rand(-300, -d.len);
      }
    }
    requestAnimationFrame(draw);
  }

  if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    requestAnimationFrame(draw);
  }

  // Hide rain once user scrolled past the hero
  const onScroll = () => {
    const heroBottom =
      (hero?.offsetTop || 0) + (hero?.offsetHeight || window.innerHeight);
    const past = window.scrollY > heroBottom - 120;
    canvas.classList.toggle("is-hidden", past);
    running = !past;
  };
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();
}

/* ══════════════════════════════════════════
   SPRING — ambient petal layer bounded to HERO
   Mix: 27% magnolia · 22% camellia · 20% bird cherry · 13% rose · 18% fireflies
   Physics:
     • 2D value-noise flow field (curl-style wind that evolves over time)
     • Per-petal z-depth → size/speed/alpha parallax (2.5D feel)
     • 2-3 invisible micro-vortex attractors that drift across the hero,
       each with fade-in/out, giving real "swirl" patches
     • Cursor nudge + scroll-push (kept from previous version)
     • Adaptive density: rolling FPS budget bumps count up/down
     • prefers-reduced-motion: layer fully removed (no animation at all)
════════════════════════════════════════════ */
function initSpring() {
  const canvas = document.getElementById("snowCanvas");
  if (!canvas) return;
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    canvas.remove();
    return;
  }
  const ctx = canvas.getContext("2d");
  const hero = document.getElementById("hero");
  if (!hero) {
    canvas.remove();
    return;
  }

  let W = 0,
    H = 0,
    dpr = 1,
    running = true;
  const parts = [];
  let cursorNX = 0,
    cursorNY = 0;
  let scrollPush = 0,
    lastSY = window.scrollY;
  let t = 0; // accumulated frame time (units: frames)
  const startedAt = performance.now();

  /* ── Spring palettes (kept identical to previous version) ── */
  const PAL_MAGNOLIA = [
    { r: 255, g: 248, b: 240 },
    { r: 255, g: 238, b: 225 },
    { r: 252, g: 228, b: 210 },
    { r: 255, g: 252, b: 248 },
  ];
  const PAL_CAMELLIA = [
    { r: 220, g: 80, b: 120 },
    { r: 240, g: 100, b: 145 },
    { r: 195, g: 55, b: 95 },
    { r: 255, g: 130, b: 170 },
  ];
  const PAL_CHERRY = [
    { r: 255, g: 252, b: 255 },
    { r: 250, g: 242, b: 252 },
    { r: 255, g: 248, b: 252 },
  ];
  const PAL_ROSE = [
    { r: 198, g: 28, b: 48 },
    { r: 218, g: 38, b: 58 },
    { r: 175, g: 18, b: 38 },
    { r: 208, g: 45, b: 65 },
  ];
  const PAL_GLOW = [
    { r: 255, g: 220, b: 160 },
    { r: 255, g: 200, b: 120 },
    { r: 232, g: 99, b: 26 },
    { r: 255, g: 245, b: 200 },
  ];

  const TWO_PI = Math.PI * 2;
  function rand(a, b) {
    return a + Math.random() * (b - a);
  }
  function pick(a) {
    return a[(Math.random() * a.length) | 0];
  }

  /* ── Value-noise based flow field ──
     A tileable 2D noise sampled at (x*scale + t*drift, y*scale).
     We treat noise output ∈ [0,1] as an angle ∈ [0, 2π] of wind direction.
     Adjacent samples vary smoothly → particles trace organic curl-like paths. */
  function hash2(ix, iy) {
    let h = (ix | 0) * 374761393 + (iy | 0) * 668265263;
    h = (h ^ (h >>> 13)) >>> 0;
    h = (h * 1274126177) >>> 0;
    return ((h ^ (h >>> 16)) >>> 0) / 0xffffffff;
  }
  function fade(s) {
    return s * s * (3 - 2 * s);
  } // smoothstep
  function valueNoise(nx, ny) {
    const xi = Math.floor(nx),
      yi = Math.floor(ny);
    const xf = nx - xi,
      yf = ny - yi;
    const u = fade(xf),
      v = fade(yf);
    const a = hash2(xi, yi);
    const b = hash2(xi + 1, yi);
    const c = hash2(xi, yi + 1);
    const d = hash2(xi + 1, yi + 1);
    return (a + (b - a) * u) * (1 - v) + (c + (d - c) * u) * v;
  }
  // Wind angle at world point (x, y) at time t. 0.003 = grid cell ~333 px.
  // Slightly different scales for X vs Y so the field isn't visibly grid-aligned.
  function flowAngle(x, y) {
    const n = valueNoise(x * 0.0028 + t * 0.0035, y * 0.0034 + t * 0.0017);
    return n * TWO_PI;
  }

  /* ── Micro-vortices ──
     Soft-edged attractor points that drift across the hero. Within their
     radius particles get a tangential velocity (perpendicular to the
     radius vector) → genuine "swirl" patches that fade in & out. */
  const vortices = [];
  function makeVortex() {
    const life = rand(420, 720); // ~7-12 sec at 60fps
    return {
      cx: rand(W * 0.15, W * 0.85),
      cy: rand(H * 0.2, H * 0.8),
      vx: rand(-0.08, 0.08),
      vy: rand(-0.05, 0.05),
      radius: rand(110, 180),
      strength: rand(0.55, 1.0) * (Math.random() < 0.5 ? 1 : -1),
      life,
      age: 0,
    };
  }
  function ensureVortices() {
    const want = window.innerWidth <= 700 ? 1 : 2;
    while (vortices.length < want) vortices.push(makeVortex());
  }

  function resize() {
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    W = hero.clientWidth;
    H = hero.clientHeight;
    canvas.width = Math.floor(W * dpr);
    canvas.height = Math.floor(H * dpr);
    canvas.style.width = W + "px";
    canvas.style.height = H + "px";
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  /* ── Particle factories ──
     `z` ∈ [0, 1] is depth: 0 = far/small/sharp/fast, 1 = near/large/soft/slow. */
  function baseP(pal) {
    const c = pick(pal);
    const z = Math.random() ** 0.7; // bias toward background a bit
    const speedScale = 0.55 + 0.55 * z; // far ones move slower (parallax)
    return {
      x: rand(-20, W + 20),
      y: rand(-H * 0.55, 0),
      z,
      vx: rand(-0.05, 0.05) * speedScale,
      vy: rand(0.06, 0.18) * speedScale,
      driftAmp: rand(0.2, 0.7),
      driftPh: rand(0, TWO_PI),
      rot: rand(0, TWO_PI),
      rotSpd: rand(-0.02, 0.02),
      alpha: (0.4 + 0.45 * z) * rand(0.85, 1.05),
      bc: c,
      color: { ...c },
      windResp: 0.35 + 0.65 * (1 - z), // far ones are more wind-pushed
      colorAng: rand(0, TWO_PI),
      // ~22% of petals get explicit color shimmer (replaces previous swirl flag)
      shimmer: Math.random() < 0.22,
    };
  }

  const mkMagnolia = () => {
    const p = baseP(PAL_MAGNOLIA);
    const s = 0.7 + 0.6 * p.z;
    return { ...p, type: "M", pw: rand(9, 16) * s, ph: rand(6, 11) * s };
  };
  const mkCamellia = () => {
    const p = baseP(PAL_CAMELLIA);
    const s = 0.7 + 0.6 * p.z;
    return { ...p, type: "Ca", pw: rand(7, 12) * s, ph: rand(5, 9) * s };
  };
  const mkCherry = () => {
    const p = baseP(PAL_CHERRY);
    const s = 0.7 + 0.6 * p.z;
    return { ...p, type: "Ch", sz: rand(3, 5.5) * s };
  };
  const mkRose = () => {
    const p = baseP(PAL_ROSE);
    const s = 0.7 + 0.6 * p.z;
    return { ...p, type: "R", pw: rand(8, 14) * s, ph: rand(5, 10) * s };
  };
  const mkGlow = (ini = false) => {
    const l = rand(300, 600);
    return {
      type: "G",
      x: rand(W * 0.06, W * 0.94),
      y: rand(H * 0.06, H * 0.94),
      sz: rand(7, 18),
      life: l,
      age: ini ? rand(0, l) : 0,
      pk: rand(0.18, 0.42),
      color: pick(PAL_GLOW),
      z: rand(0.4, 1.0),
    };
  };

  // Base counts. Adaptive density nudges these later (see frame()).
  // Mobile 60 / desktop 130 ~ doubled vs before, but distributed by parallax
  // and noise field so visual density is even, not crowded.
  function baseCounts() {
    const t = window.innerWidth <= 700 ? 60 : 130;
    return {
      M: Math.round(t * 0.27),
      Ca: Math.round(t * 0.22),
      Ch: Math.round(t * 0.2),
      R: Math.round(t * 0.13),
      G: Math.round(t * 0.18),
    };
  }
  let target = baseCounts();
  const PETAL_FACTORIES = {
    M: mkMagnolia,
    Ca: mkCamellia,
    Ch: mkCherry,
    R: mkRose,
  };

  function populate() {
    parts.length = 0;
    target = baseCounts();
    const fill = (f, n) => {
      for (let i = 0; i < n; i++) {
        const p = f();
        p.y = rand(-H, H * 0.9); // fully populate vertically on first frame
        parts.push(p);
      }
    };
    fill(mkMagnolia, target.M);
    fill(mkCamellia, target.Ca);
    fill(mkCherry, target.Ch);
    fill(mkRose, target.R);
    for (let i = 0; i < target.G; i++) parts.push(mkGlow(true));
    ensureVortices();
  }

  /* ── Drawers ──
     `drawPetal` now takes a per-type silhouette helper that traces a soft
     teardrop bezier (no PNG textures: vector primitives + radial halo
     reads as flower petals while staying GPU-cheap). */
  function petalPath(pw, ph, kind) {
    ctx.beginPath();
    if (kind === "M") {
      // Magnolia: rounded almond with a slight tip
      ctx.moveTo(0, -ph);
      ctx.bezierCurveTo(pw, -ph * 0.55, pw * 0.92, ph * 0.55, 0, ph);
      ctx.bezierCurveTo(-pw * 0.92, ph * 0.55, -pw, -ph * 0.55, 0, -ph);
    } else if (kind === "Ca") {
      // Camellia: wide rounded oval with subtle waist
      ctx.moveTo(0, -ph);
      ctx.bezierCurveTo(pw * 1.05, -ph * 0.35, pw * 0.85, ph * 0.85, 0, ph);
      ctx.bezierCurveTo(-pw * 0.85, ph * 0.85, -pw * 1.05, -ph * 0.35, 0, -ph);
    } else {
      // Rose petal: heart-shaped with a notched top
      ctx.moveTo(0, -ph * 0.65);
      ctx.bezierCurveTo(pw * 0.9, -ph, pw, ph * 0.4, 0, ph);
      ctx.bezierCurveTo(-pw, ph * 0.4, -pw * 0.9, -ph, 0, -ph * 0.65);
      ctx.bezierCurveTo(
        -pw * 0.18,
        -ph * 0.78,
        pw * 0.18,
        -ph * 0.78,
        0,
        -ph * 0.65,
      );
    }
  }

  function drawPetal(p, kind) {
    const c = p.color;
    const pw = p.pw / 2,
      ph = p.ph / 2;
    const haloR = Math.max(pw, ph) * 2.1;

    ctx.save();
    ctx.translate(p.x, p.y);
    ctx.rotate(p.rot);

    // Soft halo (depth-of-field cue: stronger for near petals)
    const haloA = p.alpha * (0.1 + 0.18 * p.z);
    const halo = ctx.createRadialGradient(0, 0, 0, 0, 0, haloR);
    halo.addColorStop(0, `rgba(${c.r},${c.g},${c.b},${haloA})`);
    halo.addColorStop(1, `rgba(${c.r},${c.g},${c.b},0)`);
    ctx.fillStyle = halo;
    ctx.beginPath();
    ctx.ellipse(0, 0, haloR, haloR * 0.8, 0, 0, TWO_PI);
    ctx.fill();

    // Body
    petalPath(pw, ph, kind);
    ctx.fillStyle = `rgba(${c.r},${c.g},${c.b},${p.alpha})`;
    ctx.fill();

    // Center vein — only on near petals (visible) to avoid noise on far ones
    if (p.z > 0.55) {
      ctx.strokeStyle = `rgba(${Math.min(255, c.r + 38)},${Math.min(255, c.g + 38)},${Math.min(255, c.b + 38)},${p.alpha * 0.22})`;
      ctx.lineWidth = 0.4;
      ctx.beginPath();
      ctx.moveTo(0, -ph * 0.55);
      ctx.lineTo(0, ph * 0.55);
      ctx.stroke();
    }
    ctx.restore();
  }

  function drawCherry(p) {
    ctx.save();
    ctx.translate(p.x, p.y);
    const c = p.color,
      sz = p.sz;
    const gr = ctx.createRadialGradient(0, 0, 0, 0, 0, sz);
    gr.addColorStop(0, `rgba(${c.r},${c.g},${c.b},${p.alpha})`);
    gr.addColorStop(0.6, `rgba(${c.r},${c.g},${c.b},${p.alpha * 0.4})`);
    gr.addColorStop(1, `rgba(${c.r},${c.g},${c.b},0)`);
    ctx.fillStyle = gr;
    ctx.beginPath();
    ctx.arc(0, 0, sz, 0, TWO_PI);
    ctx.fill();
    ctx.restore();
  }

  function drawGlow(g) {
    const tt = g.age / g.life,
      env = Math.sin(Math.PI * tt),
      a = g.pk * env;
    if (a < 0.005) return;
    const c = g.color,
      r = g.sz * (0.7 + 0.3 * env);
    const gr = ctx.createRadialGradient(g.x, g.y, 0, g.x, g.y, r);
    gr.addColorStop(0, `rgba(${c.r},${c.g},${c.b},${a})`);
    gr.addColorStop(0.45, `rgba(${c.r},${c.g},${c.b},${a * 0.28})`);
    gr.addColorStop(1, `rgba(${c.r},${c.g},${c.b},0)`);
    ctx.fillStyle = gr;
    ctx.beginPath();
    ctx.arc(g.x, g.y, r, 0, TWO_PI);
    ctx.fill();
  }

  /* ── Adaptive density ──
     Track avg frame delta; if we drop below 50fps for ~1s, prune 10% of
     petals. If we sit above 58fps with headroom, allow growth back to
     baseCounts(). Mostly a no-op on healthy machines. */
  let frameAvgMs = 16,
    lastT = performance.now();
  function adaptDensity() {
    const totalPetals = parts.filter((p) => p.type !== "G").length;
    const baseTotal = target.M + target.Ca + target.Ch + target.R;
    const minTotal = Math.round(baseTotal * 0.45);

    if (frameAvgMs > 20 && totalPetals > minTotal) {
      // Drop 10% from the back of the array
      const drop = Math.max(2, Math.round(totalPetals * 0.1));
      let removed = 0;
      for (let i = parts.length - 1; i >= 0 && removed < drop; i--) {
        if (parts[i].type !== "G") {
          parts.splice(i, 1);
          removed++;
        }
      }
    } else if (frameAvgMs < 14 && totalPetals < baseTotal) {
      // Grow back, picking type proportionally
      const types = ["M", "Ca", "Ch", "R"];
      for (
        let i = 0;
        i < 6 && parts.filter((p) => p.type !== "G").length < baseTotal;
        i++
      ) {
        const tp = types[(Math.random() * types.length) | 0];
        parts.push(PETAL_FACTORIES[tp]());
      }
    }
  }

  /* ── Frame ── */
  function frame(now) {
    if (!running) return;
    t += 1;

    // Frame-time EMA (used by adaptDensity below).
    const dt = now - lastT;
    if (dt > 0 && dt < 200) frameAvgMs = frameAvgMs * 0.92 + dt * 0.08;
    lastT = now;
    if ((t | 0) % 60 === 0) adaptDensity();
    if ((t | 0) % 240 === 0) ensureVortices();

    // Scroll push — same as before, just slightly softer.
    const sy = window.scrollY;
    scrollPush = (sy - lastSY) * 0.2;
    lastSY = sy;
    scrollPush *= 0.82;

    // Advect vortices and fade by life.
    for (let i = vortices.length - 1; i >= 0; i--) {
      const v = vortices[i];
      v.cx += v.vx;
      v.cy += v.vy;
      v.age += 1;
      if (
        v.cx < -200 ||
        v.cx > W + 200 ||
        v.cy < -200 ||
        v.cy > H + 200 ||
        v.age > v.life
      ) {
        vortices.splice(i, 1);
      }
    }

    ctx.clearRect(0, 0, W, H);

    for (const p of parts) {
      if (p.type === "G") {
        p.age++;
        if (p.age >= p.life) Object.assign(p, mkGlow(false));
        drawGlow(p);
        continue;
      }

      // ── Wind from flow field ──
      const ang = flowAngle(p.x, p.y);
      const windMag = 0.34 * p.windResp;
      const fwx = Math.cos(ang) * windMag;
      const fwy = Math.sin(ang) * windMag * 0.55; // bias toward horizontal

      // ── Vortex contribution (tangential velocity inside radius) ──
      let vxAdd = 0,
        vyAdd = 0;
      for (const v of vortices) {
        const dx = p.x - v.cx,
          dy = p.y - v.cy;
        const d2 = dx * dx + dy * dy;
        if (d2 > v.radius * v.radius) continue;
        const d = Math.sqrt(d2) || 1;
        const fall = 1 - d / v.radius; // 0..1
        // Vortex envelope: ramp in/out over life so swirls fade smoothly
        const env = Math.sin(Math.PI * (v.age / v.life));
        const k = v.strength * fall * env * 0.55;
        // Tangent = (-dy, dx) / d
        vxAdd += (-dy / d) * k;
        vyAdd += (dx / d) * k;
      }

      const evx = fwx + vxAdd + cursorNX * 0.012;
      const evy = fwy + vyAdd + scrollPush * 0.05 + cursorNY * 0.008;

      p.driftPh += 0.005;
      p.x += p.vx + Math.sin(p.driftPh) * p.driftAmp * 0.07 + evx;
      p.y += p.vy + evy;
      p.rot += p.rotSpd + (vxAdd || vyAdd ? 0.024 : 0);

      if (p.shimmer) {
        p.colorAng += 0.008;
        const sh = Math.sin(p.colorAng) * 22;
        p.color = {
          r: Math.min(255, Math.max(0, (p.bc.r + sh) | 0)),
          g: Math.min(255, Math.max(0, (p.bc.g + sh * 0.35) | 0)),
          b: p.bc.b,
        };
      }

      // Wrap petals that escape the canvas
      if (p.y - 24 > H || p.x < -90 || p.x > W + 90) {
        const f = PETAL_FACTORIES[p.type];
        Object.assign(p, f(), { y: -20, x: rand(0, W) });
        continue;
      }

      if (p.type === "M") drawPetal(p, "M");
      else if (p.type === "Ca") drawPetal(p, "Ca");
      else if (p.type === "Ch") drawCherry(p);
      else drawPetal(p, "R");
    }
    requestAnimationFrame(frame);
  }

  window.addEventListener(
    "mousemove",
    (e) => {
      cursorNX = (e.clientX - W / 2) / (W / 2);
      cursorNY = (e.clientY - H / 2) / (H / 2);
    },
    { passive: true },
  );

  resize();
  populate();
  requestAnimationFrame(frame);
  window.addEventListener(
    "resize",
    () => {
      resize();
      populate();
    },
    { passive: true },
  );

  const io = new IntersectionObserver(
    (entries) => {
      entries.forEach((e) => {
        const s = e.isIntersecting;
        if (s && !running) {
          running = true;
          lastT = performance.now();
          requestAnimationFrame(frame);
        }
        running = s;
        canvas.style.opacity = s ? "1" : "0";
      });
    },
    { threshold: 0 },
  );
  io.observe(hero);

  // Discreet "warm-up" period: skip adaptive density for the first 1.5s while
  // FPS averages settle (otherwise initial spike from populate() can prune too hard).
  setTimeout(
    () => {
      /* no-op marker; lastT was already set */
    },
    1500 - (performance.now() - startedAt),
  );
}

/* Ambient blobs become visible when styles section enters viewport */
function initAmbientBlobs() {
  const blobs = document.querySelector(".ambient-blobs");
  const styles = document.getElementById("styles");
  if (!blobs || !styles) return;
  const io = new IntersectionObserver(
    (entries) => {
      entries.forEach((e) =>
        blobs.classList.toggle("is-visible", e.isIntersecting),
      );
    },
    { threshold: 0.05 },
  );
  io.observe(styles);
  // Also show when FAQ visible
  const faq = document.getElementById("faq");
  if (faq) io.observe(faq);
}

/* ══════════════════════════════════════════
   NAVIGATION
══════════════════════════════════════════ */
function initNav() {
  const nav = document.getElementById("siteNav");
  const burger = document.getElementById("navBurger");
  const links = document.getElementById("navLinks");
  if (!nav) return;

  const onScroll = () => nav.classList.toggle("scrolled", window.scrollY > 40);
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();

  burger?.addEventListener("click", () => {
    const open = links.classList.toggle("mobile-open");
    burger.classList.toggle("active", open);
  });
  links?.querySelectorAll("a").forEach((a) => {
    a.addEventListener("click", () => {
      links.classList.remove("mobile-open");
      burger.classList.remove("active");
    });
  });
}

/* ══════════════════════════════════════════
   PHOTO SLIDER — desktop + polished mobile (centered, soft transition)
══════════════════════════════════════════ */
function initSlider() {
  const track = document.getElementById("sliderTrack");
  const dotsEl = document.getElementById("sliderDots");
  const prev = document.getElementById("sliderPrev");
  const next = document.getElementById("sliderNext");
  if (!track) return;

  const slides = Array.from(track.querySelectorAll(".slide"));
  const total = slides.length;
  let current = 0,
    autoTimer = null;

  slides.forEach((_, i) => {
    const d = document.createElement("button");
    d.className = "slider-dot" + (i === 0 ? " active" : "");
    d.setAttribute("aria-label", `Slide ${i + 1}`);
    d.addEventListener("click", () => goTo(i));
    dotsEl.appendChild(d);
  });

  function centerOffsetForIndex(index) {
    const slide = slides[index];
    if (!slide) return 0;
    // Centre the active slide in the viewport on every breakpoint. With the
    // `.slider-track` symmetric padding `calc((100% - 340px) / 2)` the very
    // first slide is already centred at offset = 0, so the maths is
    // identical for desktop and mobile.
    const containerWidth = track.parentElement.clientWidth;
    const slideWidth = slide.offsetWidth;
    return slide.offsetLeft - (containerWidth - slideWidth) / 2;
  }

  function goTo(index, animated = true) {
    current = ((index % total) + total) % total;
    const offset = centerOffsetForIndex(current);
    if (!animated) track.style.transition = "none";
    // `${-offset}` (with a leading minus) handles a negative offset correctly
    // — `-${negativeNumber}` would produce an invalid `--N` CSS value.
    track.style.transform = `translateX(${-offset}px)`;
    if (!animated)
      requestAnimationFrame(() => {
        track.style.transition = "";
      });
    dotsEl
      .querySelectorAll(".slider-dot")
      .forEach((d, i) => d.classList.toggle("active", i === current));
    slides.forEach((s, i) => s.classList.toggle("is-active", i === current));
  }
  function startAuto() {
    stopAuto();
    autoTimer = setInterval(() => goTo(current + 1), 4800);
  }
  function stopAuto() {
    clearInterval(autoTimer);
  }

  prev.addEventListener("click", () => {
    stopAuto();
    goTo(current - 1);
    startAuto();
  });
  next.addEventListener("click", () => {
    stopAuto();
    goTo(current + 1);
    startAuto();
  });

  // Touch/pointer swipe — with live drag feedback for better mobile feel
  let dragStartX = null;
  let dragStartY = null;
  let dragBase = 0; // base offset at drag start (in px, negative)
  let isHorizontal = null; // null until the user has moved enough
  const SWIPE_THRESHOLD = 48; // px needed to commit swipe

  function currentBaseOffset() {
    const m = /translateX\(-?([0-9.]+)px\)/.exec(track.style.transform || "");
    return m ? parseFloat(m[1]) : 0;
  }

  track.addEventListener("pointerdown", (e) => {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    dragStartX = e.clientX;
    dragStartY = e.clientY;
    dragBase = currentBaseOffset();
    isHorizontal = null;
    stopAuto();
    try {
      track.setPointerCapture(e.pointerId);
    } catch {}
  });

  track.addEventListener("pointermove", (e) => {
    if (dragStartX === null) return;
    const dx = e.clientX - dragStartX;
    const dy = e.clientY - dragStartY;
    if (isHorizontal === null) {
      if (Math.abs(dx) < 6 && Math.abs(dy) < 6) return;
      isHorizontal = Math.abs(dx) > Math.abs(dy);
      if (!isHorizontal) {
        dragStartX = null;
        return;
      } // let vertical scroll through
    }
    // Visual drag
    track.style.transition = "none";
    // Rubber-band at extremes
    let applied = dx;
    if ((current === 0 && dx > 0) || (current === total - 1 && dx < 0)) {
      applied = dx * 0.35;
    }
    track.style.transform = `translateX(-${dragBase - applied}px)`;
  });

  function endDrag(e) {
    if (dragStartX === null) return;
    const dx = (e?.clientX ?? dragStartX) - dragStartX;
    track.style.transition = "";
    if (isHorizontal && Math.abs(dx) > SWIPE_THRESHOLD) {
      goTo(current + (dx < 0 ? 1 : -1));
    } else {
      // snap back to current
      goTo(current, true);
    }
    dragStartX = null;
    dragStartY = null;
    isHorizontal = null;
    startAuto();
  }

  track.addEventListener("pointerup", endDrag);
  track.addEventListener("pointercancel", endDrag);
  track.addEventListener("pointerleave", endDrag);

  goTo(0, false);
  startAuto();
  window.addEventListener("resize", () => goTo(current, false), {
    passive: true,
  });
}

/* ══════════════════════════════════════════
   SCROLL REVEAL
══════════════════════════════════════════ */
function initReveal() {
  // The styles grid is treated as one cascading group: when its top edge
  // enters the viewport, every card inside flips to `.visible` at once and
  // CSS `:nth-child` transition-delays orchestrate the soft wave reveal.
  // Without this, each card's own IntersectionObserver entry would fire at
  // a slightly different time on fast scrolls and the cascade would look
  // jittery instead of choreographed.
  const stylesGrid = document.querySelector(".styles-grid");

  const items = [...document.querySelectorAll(".reveal")].filter(
    (el) => !(stylesGrid && stylesGrid.contains(el)),
  );
  const io = new IntersectionObserver(
    (entries) => {
      entries.forEach((e) => {
        if (e.isIntersecting) {
          e.target.classList.add("visible");
          io.unobserve(e.target);
        }
      });
    },
    { threshold: 0.08, rootMargin: "0px 0px -24px 0px" },
  );
  items.forEach((el, i) => {
    el.style.transitionDelay = `${(i % 6) * 0.04}s`;
    io.observe(el);
  });

  if (stylesGrid) {
    const groupIO = new IntersectionObserver(
      (entries) => {
        entries.forEach((e) => {
          if (e.isIntersecting) {
            // Reveal all children together — CSS stagger handles the timing.
            stylesGrid
              .querySelectorAll(".reveal")
              .forEach((c) => c.classList.add("visible"));
            groupIO.unobserve(e.target);
          }
        });
      },
      { threshold: 0.05, rootMargin: "0px 0px -40px 0px" },
    );
    groupIO.observe(stylesGrid);
  }
}

/* ══════════════════════════════════════════
   STYLE CARDS (page → chat)
══════════════════════════════════════════ */
function initStyleCards() {
  document
    .querySelectorAll(".style-card:not(.style-custom)")
    .forEach((card) => {
      card.addEventListener("click", () => {
        const code = card.dataset.style;
        // The user already chose a style on the landing — open the chat
        // without re-asking, and go straight into onStylePick. If they have
        // an unfinished order, _openChatInternal still resumes it instead.
        _openChatInternal({ startWithStyle: code });
      });
    });
}

/* ══════════════════════════════════════════
   HERO CTA ARROW + SCROLL TEASE — timed hints
══════════════════════════════════════════ */
function initHeroHints() {
  const arrow = document.getElementById("heroCtaArrow");
  const cta = document.getElementById("heroCta");
  const tease = document.getElementById("heroScrollTease");
  if (!arrow || !cta || !tease) return;

  // Scroll-tease: appears 1.8s after load, stays until user scrolls ~200px
  setTimeout(() => tease.classList.add("is-shown"), 1800);
  window.addEventListener(
    "scroll",
    () => {
      if (window.scrollY > 160) tease.classList.remove("is-shown");
    },
    { passive: true },
  );

  // CTA hint: shows at 8s, hides at 16s — only if user still on hero
  setTimeout(() => {
    if (window.scrollY > 300) return;
    arrow.classList.add("is-shown");
    setTimeout(() => arrow.classList.remove("is-shown"), 8000);
  }, 8000);
}

/* ══════════════════════════════════════════
   FAQ — smooth open/close
   ───────────────────────────────────────────
   Native <details> snaps content in/out — feels jerky. We override:

   • preventDefault on <summary> click → we own the open/close timing
   • measure scrollHeight, transition `height: 0 ↔ NNNpx` for predictable
     pixel-accurate animation in every browser
   • clear the inline `height` on transitionend so [open]-state CSS takes
     over (height: auto via the grid-rows fallback)
   • respect prefers-reduced-motion (CSS strips the transition; we still
     toggle the `open` attribute synchronously so functionality is
     preserved)
   • mark .faq-content with data-anim="js" so the CSS path switches from
     the grid-rows fallback to the JS-driven height transition
══════════════════════════════════════════ */
function initFaq() {
  const items = document.querySelectorAll(".faq-item");
  if (!items.length) return;

  const reduceMotion = window.matchMedia(
    "(prefers-reduced-motion: reduce)",
  ).matches;

  items.forEach((item) => {
    const summary = item.querySelector(":scope > summary");
    const content = item.querySelector(":scope > .faq-content");
    if (!summary || !content) return;

    // Hand ownership of the height transition over to JS — see styles.css.
    content.setAttribute("data-anim", "js");

    summary.addEventListener("click", (e) => {
      // We always intercept the native toggle so we control timing.
      e.preventDefault();

      if (reduceMotion) {
        // Honor the user's accessibility preference: no animation at all.
        if (item.hasAttribute("open")) item.removeAttribute("open");
        else item.setAttribute("open", "");
        return;
      }

      const isOpen = item.hasAttribute("open");

      // Cancel an in-flight animation on the same item before starting a
      // new one. transitionend handler on the old animation reads the
      // current state, which `_animDir` lets us suppress cleanly.
      if (content._animEnd) {
        content.removeEventListener("transitionend", content._animEnd);
        content._animEnd = null;
      }

      if (isOpen) {
        // Closing: read current rendered height, lock it, then drop to 0.
        const startH = content.getBoundingClientRect().height;
        content.style.height = startH + "px";
        // Force layout flush so the browser commits the start frame before
        // we set the target — otherwise it skips straight to 0.
        content.offsetHeight; // eslint-disable-line no-unused-expressions
        requestAnimationFrame(() => {
          content.style.height = "0px";
        });
        const onEnd = (ev) => {
          if (ev.target !== content || ev.propertyName !== "height") return;
          content.removeEventListener("transitionend", onEnd);
          content._animEnd = null;
          item.removeAttribute("open");
          content.style.height = "";
        };
        content._animEnd = onEnd;
        content.addEventListener("transitionend", onEnd);
      } else {
        // Opening: set [open] first so layout exists, measure, then animate
        // 0 → measured. Set initial height: 0 inline so the first
        // requestAnimationFrame transitions from a known starting point.
        item.setAttribute("open", "");
        content.style.height = "0px";
        // scrollHeight is the natural laid-out height of the inner content.
        const targetH = content.scrollHeight;
        content.offsetHeight; // eslint-disable-line no-unused-expressions
        requestAnimationFrame(() => {
          content.style.height = targetH + "px";
        });
        const onEnd = (ev) => {
          if (ev.target !== content || ev.propertyName !== "height") return;
          content.removeEventListener("transitionend", onEnd);
          content._animEnd = null;
          // Drop the inline height so content can reflow naturally if
          // viewport / font-size changes while the panel is open.
          content.style.height = "";
        };
        content._animEnd = onEnd;
        content.addEventListener("transitionend", onEnd);
      }
    });
  });
}

/* ══════════════════════════════════════════
   CHAT BOT — Full Order Flow
══════════════════════════════════════════ */
let chatState = _emptyChatState();
let pollController = null;

function _emptyChatState() {
  return {
    step: "init",
    style: null,
    styleDesc: null,
    photos: [], // array of File
    mode: null, // 'piece' | 'package' | 'balance'
    tariffCode: null, // only for packages
    photosCount: 1, // total photos in the order
    launchNow: 1, // how many to launch right now (rest → balance)
    priceRub: 100,
    orderKey: null,
    sessionToken: null,
    name: null,
    contact: null,
    wishes: null,
    wishesRequired: false, // true for service styles (retouch_clean)
    payTimer: null, // {startMs, delaySec}
    // Long-poll cursor (persisted across reloads so reopening the tab won't
    // re-render the same delivered photos).
    sinceIdx: 0,
    // Keeps the delivered orderKey around for a "thanks" reaction even after
    // the session is terminated — but `orderKey` is wiped so future typed
    // messages are NOT attached to the old order (bug: stale cross-posting).
    lastDeliveredKey: null,
    photosDelivered: 0, // count of photo deliverables rendered this session
  };
}

function resetState() {
  chatState = _emptyChatState();
  hideUpload();
  hideOpts();
  _saveChatHistory();
}

/* ── Chat persistence helpers ── */
// _saveChatHistoryNow() does the actual JSON.stringify + localStorage write.
// _saveChatHistory() is the public, debounced wrapper — addMsg, the poll loop
// and other high-frequency call sites use this to avoid 5–10 redundant writes
// per chat burst.  A beforeunload flush guarantees no history is lost if the
// tab closes during the 250 ms debounce window.
function _saveChatHistoryNow() {
  try {
    const msgs = document.getElementById(CHAT_MESSAGES_ID);
    const opts = document.getElementById("chatOptions");
    const serializableState = { ...chatState, photos: [], payTimer: null };
    const data = {
      html: msgs ? msgs.innerHTML : "",
      // Also persist the option-button row so a reload doesn't strand the
      // user on a screen with no actions. Without this, they'd see only the
      // bot messages, assume the flow is broken, and type into the chat
      // input — which would then be misread as a wish/contact/feedback
      // and silently corrupt the order in CRM.
      optsHtml: opts ? opts.innerHTML : "",
      state: serializableState,
      ts: Date.now(),
    };
    localStorage.setItem(CHAT_HISTORY_KEY, JSON.stringify(data));
  } catch {}
}
let _saveChatHistoryTimer = null;
function _saveChatHistory() {
  if (_saveChatHistoryTimer) return;
  _saveChatHistoryTimer = setTimeout(() => {
    _saveChatHistoryTimer = null;
    _saveChatHistoryNow();
  }, 250);
}
window.addEventListener("beforeunload", () => {
  if (_saveChatHistoryTimer) {
    clearTimeout(_saveChatHistoryTimer);
    _saveChatHistoryTimer = null;
  }
  _saveChatHistoryNow();
});

function _restoreChatHistory() {
  try {
    const raw = localStorage.getItem(CHAT_HISTORY_KEY);
    if (!raw) return false;
    const data = JSON.parse(raw);
    // Expire after 24 hours
    if (!data.html || !data.ts || Date.now() - data.ts > 24 * 60 * 60 * 1000) {
      localStorage.removeItem(CHAT_HISTORY_KEY);
      return false;
    }
    // If user never progressed past welcome, discard history and start fresh.
    // This prevents the duplicate welcome message bug where restored HTML
    // already has welcome content and showWelcome() would add it again.
    if (!data.state || data.state.step === "init" || !data.state.step) {
      localStorage.removeItem(CHAT_HISTORY_KEY);
      return false;
    }
    const msgs = document.getElementById(CHAT_MESSAGES_ID);
    if (msgs) msgs.innerHTML = data.html;
    // Restore option buttons too — see _saveChatHistoryNow for the reason.
    // inline `onclick="..."` handlers survive innerHTML round-tripping
    // because they're attribute-based, not addEventListener-based.
    const opts = document.getElementById("chatOptions");
    if (opts && data.optsHtml) opts.innerHTML = data.optsHtml;
    window.applyTwemoji?.(msgs);
    if (opts) window.applyTwemoji?.(opts);
    if (data.state) {
      Object.assign(chatState, data.state);
      chatState.photos = [];
      chatState.payTimer = null;
    }
    // Resume polling ONLY if the session is still active (waiting for the
    // assistant's photo).  Delivered/closed sessions should stay terminal so
    // user-typed messages don't leak into an old order_key in CRM.
    if (
      chatState.step === STEP_WAITING_RESULT &&
      chatState.orderKey &&
      chatState.sessionToken
    ) {
      startResultPolling(
        chatState.orderKey,
        chatState.sessionToken,
        chatState.sinceIdx || 0,
      );
    }
    return true;
  } catch {
    return false;
  }
}

function addMsg(type, html) {
  const msgs = document.getElementById(CHAT_MESSAGES_ID);
  const el = document.createElement("div");
  el.className = `chat-msg ${type}`;
  el.innerHTML = html;
  msgs.appendChild(el);
  window.applyTwemoji?.(el);
  msgs.scrollTo({ top: msgs.scrollHeight, behavior: "smooth" });
  _saveChatHistory();
  return el;
}

function showTyping() {
  const msgs = document.getElementById(CHAT_MESSAGES_ID);
  const el = document.createElement("div");
  el.className = "chat-typing";
  el.id = "__typing";
  el.innerHTML = "<span></span><span></span><span></span>";
  msgs.appendChild(el);
  msgs.scrollTo({ top: msgs.scrollHeight, behavior: "smooth" });
}
function hideTyping() {
  document.getElementById("__typing")?.remove();
}

function setOpts(buttons) {
  const opts = document.getElementById("chatOptions");
  opts.innerHTML = buttons
    .map(
      (b) =>
        `<button class="chat-opt${b.h ? " chat-opt--highlight" : ""}${b.back ? " chat-opt--back" : ""}" ${b.disabled ? "disabled" : ""} onclick="${b.action}">${b.l}</button>`,
    )
    .join("");
  window.applyTwemoji?.(opts);
}
function hideOpts() {
  document.getElementById("chatOptions").innerHTML = "";
}

function buildStylesGrid() {
  return (
    '<div class="chat-styles-grid">' +
    STYLES_LIST.map((s) => {
      let cls = "";
      // Priority: holiday (themed shimmer) > popular (gold) > new (blue)
      if (HOLIDAY_STYLE_CODES.has(s.code)) cls = "is-holiday";
      else if (POPULAR_STYLE_CODES.has(s.code)) cls = "popular";
      else if (NEW_STYLE_CODES.has(s.code)) cls = "is-new";
      if (s.comingSoon) {
        return `<button class="chat-style-pill ${cls} coming-soon" data-style="${s.code}" onclick="onStylePick('${s.code}')">${s.icon} ${s.name} <span class="soon-badge">скоро</span></button>`;
      }
      return `<button class="chat-style-pill ${cls}" data-style="${s.code}" onclick="onStylePick('${s.code}')">${s.icon} ${s.name}</button>`;
    }).join("") +
    "</div>"
  );
}

/* ── Welcome ── */
function showWelcome() {
  const bal = getBalance();
  const d = getClientData();
  const recentOrders = (d.orders || []).filter(
    (o) => o.time && Date.now() - o.time < 7 * 24 * 60 * 60 * 1000,
  );
  addMsg(
    "bot",
    `Привет 👋<br><br>Загрузи фото — сделаю портрет в нужном стиле.<br><br>1️⃣ Выбираешь стиль<br>2️⃣ Присылаешь фото<br>3️⃣ Получаешь результат здесь<br><br>✍️ От 99 ₽ кадр. Если что-то явно не так — напиши, разберёмся.`,
  );
  if (bal > 0) {
    addMsg(
      "bot",
      `<span class="balance-pill">💰 На балансе: ${bal} фото</span><br><em>Можно запустить без новой оплаты — просто жми «Использовать баланс».</em>`,
    );
  }
  const buttons = [{ l: "📸 Начать съёмку", action: "showStyles()", h: true }];
  if (bal > 0)
    buttons.push({
      l: `💰 Использовать баланс (${bal})`,
      action: "useBalanceFlow()",
    });
  if (recentOrders.length > 0)
    buttons.push({ l: "📋 Мои заказы", action: "showMyOrders()" });
  else
    buttons.push({
      l: "🔍 Найти заказ по коду",
      action: "showOrderRecovery()",
    });
  setOpts(buttons);
}

window.showMyOrders = function () {
  hideOpts();
  addMsg("user", "📋 Мои заказы");
  const d = getClientData();
  const orders = (d.orders || [])
    .filter((o) => o.time && Date.now() - o.time < 7 * 24 * 60 * 60 * 1000)
    .slice(-5)
    .reverse();
  if (!orders.length) {
    addMsg("bot", "Нет заказов за последние 7 дней.");
    setOpts([{ l: "← Назад", action: "goBackToWelcome()", back: true }]);
    return;
  }
  const rows = orders
    .map((o) => {
      const date = new Date(o.time).toLocaleDateString("ru-RU", {
        day: "numeric",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
      });
      const key = o.orderKey || "";
      return (
        `<div class="chat-order-row">` +
        `<span class="chat-order-meta">📅 ${date} · ${o.style || "?"}</span>` +
        (key
          ? `<code class="chat-order-key-code">${key}</code>` +
            `<button class="chat-key-copy-btn" onclick="window._copyOrderKey('${key}', this)">📋</button>`
          : "") +
        `</div>`
      );
    })
    .join("");
  addMsg("bot", `<strong>Твои заказы за 7 дней:</strong><br>${rows}`);
  const optBtns = orders
    .filter((o) => o.orderKey)
    .slice(0, 3)
    .map((o) => ({
      l: `🔄 ${(o.orderKey || "").split("-")[0]}`,
      action: `resumeOrderByKey('${o.orderKey}')`,
    }));
  optBtns.push({ l: "← Назад", action: "goBackToWelcome()", back: true });
  setOpts(optBtns);
};

window.showOrderRecovery = function () {
  hideOpts();
  addMsg("user", "🔍 Найти заказ");
  addMsg(
    "bot",
    `Введи код своего заказа в поле ниже 👇<br><em>Код приходит в чат после оформления заказа.</em>`,
  );
  chatState.step = "entering_order_key";
  setOpts([{ l: "← Отмена", action: "goBackToWelcome()", back: true }]);
};

window.resumeOrderByKey = function (key) {
  if (!key) return;
  hideOpts();
  addMsg("user", `🔄 Проверить заказ`);
  addMsg(
    "bot",
    `🔄 Проверяю заказ <code>${key}</code>…<br><em>Если он уже готов, фото появятся ниже.</em>`,
  );
  chatState.orderKey = key;
  chatState.sessionToken = "";
  chatState.sinceIdx = 0;
  chatState.step = STEP_WAITING_RESULT;
  setOpts([
    { l: "📸 Новый заказ", action: "newOrder()" },
    { l: "📱 Открыть бота", action: `window.open('${BOT_URL}', '_blank')` },
  ]);
  startResultPolling(key, "", 0);
};

window._copyOrderKey = function (key, btn) {
  const orig = btn?.textContent;
  navigator.clipboard
    .writeText(key)
    .then(() => {
      if (btn) {
        btn.textContent = "✅";
        setTimeout(() => {
          if (btn) btn.textContent = orig || "📋";
        }, 1800);
      }
    })
    .catch(() => {
      if (btn) {
        const prev = btn.previousElementSibling;
        if (prev) {
          const sel = window.getSelection();
          const r = document.createRange();
          r.selectNodeContents(prev);
          sel.removeAllRanges();
          sel.addRange(r);
        }
      }
    });
};

/* Entry from pricing cards */
window.openChat = function (tariffPreselect) {
  _openChatInternal();
  if (tariffPreselect) {
    setTimeout(() => {
      // After welcome, jump straight to style picker; tariff preselect is stored for pricing stage.
      chatState._tariffPreselect = tariffPreselect;
      showStyles();
    }, 500);
  }
};

/* ── Styles ── */
window.showStyles = function () {
  hideOpts();
  addMsg("user", "Начать съёмку");
  chatState.step = "choosing_style";
  setTimeout(() => {
    const popularNames = Array.from(POPULAR_STYLE_CODES)
      .map((c) => STYLES_LIST.find((s) => s.code === c)?.name)
      .filter(Boolean);
    addMsg("bot", `🎨 <strong>Выбери стиль</strong>` + buildStylesGrid());
    setOpts([
      { l: "✍️ Свой сценарий", action: "onCustomStyle()" },
      { l: "← Назад", action: "goBackToWelcome()", back: true },
    ]);
  }, 280);
};

window.onStylePick = function (code) {
  hideOpts();
  const style = STYLES_LIST.find((s) => s.code === code);
  if (!style) return;
  if (style.comingSoon) {
    addMsg("user", `${style.icon} ${style.name}`);
    addMsg(
      "bot",
      `🚧 <strong>${style.icon} ${style.name}</strong><br>` +
        `<em>Этот раздел скоро появится — мы уже работаем над ним! Пока выбери другой стиль 👇</em>`,
    );
    setOpts([
      { l: "← Другой стиль", action: "showStyles()", back: true },
    ]);
    return;
  }
  chatState.style = style;
  chatState.styleDesc = style.desc;
  chatState.wishesRequired = SERVICE_STYLE_CODES.has(code);
  addMsg("user", `${style.icon} ${style.name}`);

  // Holiday styles intercept the regular flow to first show a scenario picker.
  // The picker UI/helpers are registered when a holiday style is added (Stages 2/3).
  if (HOLIDAY_SCENARIO_MAP.has(code)) {
    showTyping();
    setTimeout(() => {
      hideTyping();
      window.showHolidayScenarioPicker(code);
    }, 280);
    return;
  }

  showTyping();
  setTimeout(() => {
    hideTyping();
    addMsg(
      "bot",
      `<strong>${style.icon} ${style.name}</strong><br>` +
        `<em>${style.desc}</em>`,
    );
    if (chatState.wishesRequired) {
      addMsg(
        "bot",
        `Прикрепи <strong>фото</strong>, которое надо почистить 👇<br>` +
          `<em>После оплаты на шаге пожеланий <b>обязательно</b> опиши, что именно убрать с кадра.</em>`,
      );
    } else {
      addMsg(
        "bot",
        `Прикрепи <strong>1–3 своих фото</strong> 👇<br>` +
          `<em>Идеально: лицо крупно, дневной свет, без очков и масок. Можно одно хорошее фото — 2–3 ракурса просто повышают точность.</em>`,
      );
      if (WISHES_HEAVILY_RECOMMENDED.has(code)) {
        addMsg(
          "bot",
          `⚠️ <b>Для этого стиля пожелания важны.</b> ` +
            `Образ сильно зависит от того, что ты опишешь — одежда, цвета, настроение. ` +
            `Без описания модель выберет сама, и результат может отличаться от ожидания. ` +
            `Спросим на шаге после оплаты.`,
        );
      }
    }
    showUpload();
    setOpts([{ l: "← Другой стиль", action: "goBackToStyles()", back: true }]);
    chatState.step = "uploading_photos";
  }, 600);
};

window.onCustomStyle = function () {
  hideOpts();
  chatState.style = {
    code: "custom",
    icon: "✍️",
    name: "Свой сценарий",
    desc: "",
  };
  chatState.styleDesc = "Свой сценарий — опишу в пожеланиях.";
  chatState.wishesRequired = true;
  addMsg("user", "✍️ Свой сценарий");
  _openChatInternal();
  showTyping();
  setTimeout(() => {
    hideTyping();
    addMsg(
      "bot",
      `Круто — идею опишешь на шаге пожеланий (там <b>обязательно</b> нужен текст). А пока прикрепи <strong>1–3 своих фото</strong> 👇`,
    );
    showUpload();
    setOpts([{ l: "← Другой стиль", action: "goBackToStyles()", back: true }]);
    chatState.step = "uploading_photos";
  }, 500);
};

/* ── Photo Upload ── */
function showUpload() {
  document.getElementById("chatUploadArea").style.display = "block";
  document.getElementById("uploadConfirm").style.display = "none";
  document.getElementById("uploadPreviews").innerHTML = "";
  chatState.photos = [];

  const input = document.getElementById("photoInput");
  const label = document.getElementById("uploadLabel");

  input.onchange = () => handleFiles(input.files);

  label.ondragover = (e) => {
    e.preventDefault();
    label.classList.add("drag-over");
  };
  label.ondragleave = () => label.classList.remove("drag-over");
  label.ondrop = (e) => {
    e.preventDefault();
    label.classList.remove("drag-over");
    handleFiles(e.dataTransfer.files);
  };
}
function hideUpload() {
  document.getElementById("chatUploadArea").style.display = "none";
  document.getElementById("uploadPreviews").innerHTML = "";
}
function handleFiles(fileList) {
  const files = Array.from(fileList).filter((f) => f.type.startsWith("image/"));
  for (const f of files) {
    if (chatState.photos.length >= 3) break;
    chatState.photos.push(f);
  }
  renderPreviews();
}
function renderPreviews() {
  const container = document.getElementById("uploadPreviews");
  container.innerHTML = "";
  chatState.photos.forEach((file, i) => {
    const wrap = document.createElement("div");
    wrap.className = "upload-preview-wrap";
    const img = document.createElement("img");
    img.className = "upload-preview";
    img.src = URL.createObjectURL(file);
    const btn = document.createElement("button");
    btn.className = "upload-preview-remove";
    btn.textContent = "✕";
    btn.onclick = () => {
      chatState.photos.splice(i, 1);
      renderPreviews();
    };
    wrap.appendChild(img);
    wrap.appendChild(btn);
    container.appendChild(wrap);
  });
  document.getElementById("uploadConfirm").style.display =
    chatState.photos.length > 0 ? "block" : "none";
}

window.confirmPhotos = function () {
  if (!chatState.photos.length) return;
  hideOpts();
  hideUpload();
  addMsg("user", `📷 ${chatState.photos.length} фото загружено`);
  chatState.step = "choosing_price";
  // If user entered via balance flow from welcome, skip payment and go to slider.
  if (chatState._useBalanceAfterPhotos) {
    delete chatState._useBalanceAfterPhotos;
    const bal = getBalance();
    chatState.mode = "balance";
    chatState.tariffCode = "";
    chatState.photosCount = bal;
    chatState.launchNow = 1;
    chatState.priceRub = 0;
    setTimeout(showLaunchSlider, 300);
  } else {
    setTimeout(() => showPricing(), 300);
  }
};

/* ── Pricing (beautiful card-based tariff picker) ── */
function showPricing() {
  const bal = getBalance();
  const pre = chatState._tariffPreselect;

  let html =
    `<div class="chat-tariff-head">` +
    `<strong>Сколько фото?</strong>` +
    `<p>Пакет положит остаток на баланс — спишется на следующих заказах, не сгорает.</p>` +
    `</div>`;

  // Balance card (only if user has balance)
  if (bal > 0) {
    html +=
      `<button class="chat-balance-card" onclick="useBalanceFlow()">` +
      `<span class="tariff-ico">💰</span>` +
      `<span class="tariff-body">` +
      `<span class="tariff-title">Использовать баланс</span>` +
      `<span class="tariff-note">${bal} фото уже оплачено — бесплатный запуск</span>` +
      `</span>` +
      `<span class="tariff-arrow">→</span>` +
      `</button>`;
  }

  // Packages grid
  html += `<div class="chat-tariff-grid">`;
  PACKAGES.forEach((p) => {
    const hl = (pre && p.code === pre) || p.code === "popular";
    html +=
      `<button class="chat-tariff-card ${hl ? "is-popular" : ""}" onclick="selectPackage('${p.code}')">` +
      (hl ? `<span class="tariff-badge">🔥 популярный</span>` : "") +
      `<span class="tariff-title">${p.label}</span>` +
      `<span class="tariff-count">${p.count} фото · на баланс</span>` +
      `<span class="tariff-price"><b>${p.price}</b><span class="tariff-cur">₽</span></span>` +
      `<span class="tariff-per">${p.per} ₽ / фото</span>` +
      `</button>`;
  });
  html += `</div>`;

  // Piece chips (no-balance quick-pay)
  html +=
    `<div class="chat-piece-head">или поштучно — без копилки, однократно:</div>` +
    `<div class="chat-piece-row">`;
  PIECE_PRICES.forEach((p) => {
    html +=
      `<button class="chat-piece-chip" onclick="selectPiece(${p.count},${p.price})">` +
      `<span class="chip-count">${p.label}</span>` +
      `<span class="chip-price">${p.price} ₽</span>` +
      `</button>`;
  });
  html += `</div>`;

  addMsg("bot", html);
  setOpts([{ l: "← Назад к фото", action: "goBackToPhotos()", back: true }]);
}

window.selectPackage = function (code) {
  hideOpts();
  const pkg = PACKAGES.find((p) => p.code === code);
  if (!pkg) return;
  chatState.mode = "package";
  chatState.tariffCode = code;
  chatState.photosCount = pkg.count;
  chatState.launchNow = pkg.count; // default — all now
  chatState.priceRub = pkg.price;
  addMsg("user", `${pkg.label} · ${pkg.count} фото — ${pkg.price} ₽`);
  setTimeout(showLaunchSlider, 250);
};

window.selectPiece = function (count, price) {
  hideOpts();
  chatState.mode = "piece";
  chatState.tariffCode = "";
  chatState.photosCount = count;
  chatState.launchNow = count;
  chatState.priceRub = price;
  addMsg("user", `Поштучно: ${count} фото — ${price} ₽`);
  setTimeout(() => showPayment(), 300);
};

window.useBalanceFlow = function () {
  hideOpts();
  const bal = getBalance();
  if (bal <= 0) {
    addMsg("bot", "Баланс пуст. Возвращаю к выбору оплаты.");
    setTimeout(showPricing, 400);
    return;
  }
  // If style not yet chosen (called from welcome screen), must go through
  // style selection + photo upload first before jumping to the slider.
  if (!chatState.style) {
    chatState._useBalanceAfterPhotos = true;
    addMsg("user", `💰 Использовать баланс (${bal} фото)`);
    showTyping();
    setTimeout(() => {
      hideTyping();
      const popularNames = Array.from(POPULAR_STYLE_CODES)
        .map((c) => STYLES_LIST.find((s) => s.code === c)?.name)
        .filter(Boolean);
      addMsg(
        "bot",
        `💰 На балансе <strong>${bal} фото</strong> — оплачивать не нужно.<br>Выбери стиль и пришли фото:` +
          buildStylesGrid(),
      );
      setOpts([
        { l: "✍️ Свой сценарий", action: "onCustomStyle()" },
        { l: "← Назад", action: "goBackToWelcome()", back: true },
      ]);
      chatState.step = "choosing_style";
    }, 400);
    return;
  }
  // Style + photos already chosen (called from pricing screen) — jump to slider.
  chatState.mode = "balance";
  chatState.tariffCode = "";
  chatState.photosCount = bal;
  chatState.launchNow = 1;
  chatState.priceRub = 0;
  addMsg("user", `💰 Использовать баланс (${bal} фото)`);
  setTimeout(showLaunchSlider, 250);
};

/* ── Launch-now slider: how many photos from package/balance to launch right now ── */
function showLaunchSlider() {
  const total = chatState.photosCount;

  // Single-photo orders (most common: 1-photo piece, 1-credit balance run) —
  // the range slider would have min=max=1 and just confuse the user. Skip
  // the slider UI entirely and show a direct confirm message.
  if (total <= 1) {
    chatState.launchNow = 1;
    if (chatState.mode === "balance") {
      addMsg(
        "bot",
        `У тебя <b>1 запуск</b> на балансе — запускаем его сейчас 🚀`,
      );
      setOpts([
        { l: "✅ Запустить с баланса", action: "confirmLaunch()", h: true },
        { l: "← Назад", action: "goBackToPricing()", back: true },
      ]);
    } else {
      addMsg(
        "bot",
        `Запускаем <b>1 фото</b> прямо сейчас — без остатка на баланс.`,
      );
      setOpts([
        {
          l: `Продолжить к оплате — ${chatState.priceRub} ₽`,
          action: "confirmLaunch()",
          h: true,
        },
        { l: "← Другой тариф", action: "goBackToPricing()", back: true },
      ]);
    }
    return;
  }

  const msg = addMsg(
    "bot",
    `Сколько фото запустить <strong>сейчас</strong>? <em>Остальное капнет на баланс.</em>`,
  );
  const wrap = document.createElement("div");
  wrap.className = "chat-slider-wrap";
  wrap.innerHTML = `
    <div class="chat-slider-label">
      <span>Сейчас: <b id="lnCount">${chatState.launchNow}</b> из ${total}</span>
      <span id="lnRemain">→ на баланс: ${total - chatState.launchNow}</span>
    </div>
    <input id="launchNowRange" class="chat-slider-range" type="range"
           min="1" max="${total}" step="1" value="${chatState.launchNow}" />
  `;
  msg.appendChild(wrap);

  const range = wrap.querySelector("#launchNowRange");
  const countEl = wrap.querySelector("#lnCount");
  const remEl = wrap.querySelector("#lnRemain");
  function syncUi(v) {
    const pct = ((v - 1) / Math.max(1, total - 1)) * 100;
    range.style.setProperty("--pct", pct + "%");
    countEl.textContent = v;
    remEl.textContent = `→ на баланс: ${total - v}`;
    chatState.launchNow = v;
  }
  syncUi(Number(range.value));
  range.addEventListener("input", () => syncUi(Number(range.value)));

  const primaryLabel =
    chatState.mode === "balance"
      ? `✅ Запустить ${chatState.launchNow} фото с баланса`
      : `Продолжить к оплате — ${chatState.priceRub} ₽`;

  const buttons = [
    { l: primaryLabel, action: "confirmLaunch()", h: true },
    { l: "← Другой тариф", action: "goBackToPricing()", back: true },
  ];
  setOpts(buttons);

  // Update the primary button text live
  range.addEventListener("input", () => {
    const primary =
      chatState.mode === "balance"
        ? `✅ Запустить ${chatState.launchNow} фото с баланса`
        : `Продолжить к оплате — ${chatState.priceRub} ₽`;
    const btn = document.querySelector(".chat-options .chat-opt--highlight");
    if (btn) btn.innerHTML = primary;
  });
}

window.confirmLaunch = function () {
  hideOpts();
  // Lock slider — confirmed count is final
  document
    .getElementById("launchNowRange")
    ?.setAttribute("disabled", "disabled");
  if (chatState.mode === "balance") {
    addMsg("user", `Запустить ${chatState.launchNow} фото с баланса`);
    // Balance orders still need wishes + optional contact
    setTimeout(() => askWishes(), 250);
  } else {
    addMsg(
      "user",
      `К оплате ${chatState.priceRub} ₽ · запуск ${chatState.launchNow}/${chatState.photosCount}`,
    );
    setTimeout(() => showPayment(), 250);
  }
};

/* Ask wishes — shared entry point used after payment OR after balance confirm */
function askWishes() {
  chatState.step = "collecting_wishes";
  showTyping();
  setTimeout(() => {
    hideTyping();
    // Style-specific hints — nudge without forcing
    const STYLE_WISH_HINTS = {
      old_money:
        "Совет: можно уточнить цвет или тип одежды — или оставь без пожеланий, ИИ выберет сам.",
      cinematic:
        "Совет: можно задать настроение, время суток или место — например «ночной бар» или «дождь на улице».",
      night_glam:
        "Совет: можно указать тип наряда — например «короткое блестящее платье» или «смокинг».",
      vintage_dinner:
        "Совет: можно уточнить образ — например «тёмное бархатное платье» или «строгий пиджак».",
      street_style:
        "Совет: можно описать желаемый outfit — например «тренч и джинсы» или «оверсайз куртка».",
      beauty:
        "Совет: можно указать тональность — например «тёплая» или «холодная», макияж — «минимальный» или «яркий».",
      riviera_summer:
        "Совет: можно добавить детали — например «в шляпе» или «у бассейна».",
      spring_bloom:
        "Совет: можно указать цвет пальто или другие детали образа.",
      bouquet:
        "Совет: можно указать тип или цвет цветов — например «красные пионы» или «полевые цветы».",
    };
    const wishHint = chatState.style?.code
      ? STYLE_WISH_HINTS[chatState.style.code]
      : null;
    if (chatState.wishesRequired) {
      addMsg(
        "bot",
        `Теперь <b>обязательно</b> опиши свои пожелания ✨<br>` +
          (chatState.style?.code === "retouch_clean"
            ? `<em>Что именно убрать с кадра — людей на фоне, предметы, дефекты, надписи.</em>`
            : `<em>Это «Свой сценарий» — опиши кадр: одежда, фон, настроение, свет.</em>`),
      );
      setOpts([
        {
          l: "⬇ Напиши пожелание в поле ниже",
          action: "focusChatInput()",
          h: true,
        },
        { l: "← Назад", action: "goBackToPricing()", back: true },
      ]);
      focusChatInput();
    } else {
      const wishesImportant = WISHES_HEAVILY_RECOMMENDED.has(
        chatState.style?.code,
      );
      if (wishesImportant) {
        addMsg(
          "bot",
          `⚠️ <b>Пожелания важны для этого стиля</b> ✨<br>` +
            `<em>Образ сильно зависит от того, что ты опишешь. Без подсказки модель выберет одежду, цвета и настроение сама — и это может отличаться от ожидания.</em>`,
        );
      } else {
        addMsg(
          "bot",
          `Есть пожелания к образу?<br>` +
            `<em>Одежда, фон, настроение — или нажми «Пропустить», и ИИ выберет сам.</em>`,
        );
      }
      if (wishHint) {
        addMsg("bot", `<em>💡 ${wishHint}</em>`);
      }
      setOpts([
        {
          l: wishesImportant
            ? "⏭ Всё равно пропустить"
            : "⏭ Пропустить",
          action: "skipWishes()",
        },
        { l: "← Назад", action: "goBackToPricing()", back: true },
      ]);
    }
  }, 400);
}

/* ── Payment ── */
function formatCard(num) {
  return num.replace(/(.{4})/g, "$1 ").trim();
}

function showPayment() {
  chatState.step = "paying";
  const prettyCard = formatCard(CARD_NUMBER);
  addMsg(
    "bot",
    `<div class="chat-payment-block">` +
      `<strong>💳 Оплата переводом</strong>` +
      `<div style="margin-top:6px">Сумма к переводу: <strong>${chatState.priceRub} ₽</strong></div>` +
      `<div class="card-num">${prettyCard}</div>` +
      `<div class="card-recipient">Получатель: <b>${CARD_RECIPIENT}</b></div>` +
      `<button class="chat-copy-btn" onclick="copyCard()">📋 Скопировать номер</button>` +
      `</div>` +
      `<br><em>После перевода нажми кнопку ниже 👇</em>`,
  );

  // Hidden delay timer — records time between "payment shown" and "I paid" tap
  chatState.payTimer = { startMs: performance.now(), delaySec: null };

  setOpts([
    { l: "✅ Я оплатил(а)", action: "onPaid()", h: true },
    { l: "← Другой тариф", action: "goBackToPricing()", back: true },
  ]);
}

window.onPaid = function () {
  hideOpts();
  // Record the delay between "pay shown" and "I paid" — server-side heuristic for instant-claim scam check
  if (chatState.payTimer && chatState.payTimer.startMs) {
    chatState.payTimer.delaySec =
      (performance.now() - chatState.payTimer.startMs) / 1000;
  }
  addMsg("user", "Я оплатил(а)");
  askWishes();
};

window.focusChatInput = function () {
  const input = document.getElementById("chatInput");
  if (input) {
    input.focus();
    input.placeholder = "Опиши пожелание…";
  }
};

window.skipWishes = function () {
  if (chatState.wishesRequired) {
    // should not happen — defensive
    addMsg(
      "bot",
      `<em>Для этого стиля пожелание обязательно — напиши его в поле ниже ⬇</em>`,
    );
    return;
  }
  hideOpts();
  chatState.wishes = "";
  addMsg("user", "Без пожеланий");
  chatState.step = "optional_contact";
  setTimeout(showOptionalContact, 250);
};

function showOptionalContact() {
  addMsg(
    "bot",
    `📱 По желанию — оставь <b>@username</b> или имя, чтобы ассистент мог быстрее написать, если понадобится.`,
  );
  setOpts([
    { l: "⏭ Пропустить — отправить заказ", action: "skipContact()", h: true },
    { l: "← Назад", action: "goBackToPricing()", back: true },
  ]);
  chatState.step = "collecting_contact";
}

window.skipContact = function () {
  hideOpts();
  chatState.name = "";
  chatState.contact = "";
  addMsg("user", "Без контакта");
  setTimeout(submitFinalOrder, 250);
};

/* ── Final submit (piece / package / balance — unified) ── */
async function submitFinalOrder() {
  hideOpts();
  showTyping();

  const delaySec = chatState.payTimer?.delaySec ?? null;

  const payload = {
    client_session: getSession(),
    name: chatState.name || "Клиент с сайта",
    contact: chatState.contact || "не указан",
    style: chatState.style
      ? `${chatState.style.icon} ${chatState.style.name}`
      : "",
    style_code: chatState.style?.code || "",
    style_description: chatState.style?.desc || "",
    prompt_override: chatState.style?.promptOverride || "",
    holiday_scenario: chatState.holidayScenario || "",
    holiday_variant: chatState.holidayVariant || "",
    wishes: chatState.wishes || "",
    photos_count: chatState.photosCount,
    launch_now: chatState.launchNow,
    price_rub: chatState.priceRub,
    payment_method:
      chatState.mode === "piece"
        ? "card"
        : chatState.mode === "balance"
          ? "balance"
          : "card",
    tariff_code: chatState.tariffCode || "",
    has_photos: chatState.photos.length > 0,
    payment_claim_delay_sec: delaySec,
  };
  await _finalizeOrderApi(payload);
}

async function _finalizeOrderApi(payload) {
  try {
    // Persist active order key before API call so tab-reopen can recover even
    // if chat history expires (2 h → 24 h is the new limit, but belt-and-suspenders).
    const resp = await fetch(`${API_BASE}/api/orders`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await resp.json().catch(() => ({ ok: false }));
    hideTyping();

    if (!data.ok) throw new Error(data.error || "api_error");

    chatState.orderKey = data.order_key;
    chatState.sessionToken = data.session_token;
    if (typeof data.balance === "number") setBalance(data.balance);
    // Persistent fallback: store active order in main STORAGE_KEY so it
    // survives chat-history expiry and allows recovery on tab reopen.
    (() => {
      const d = getClientData();
      d.activeOrder = {
        key: data.order_key,
        token: data.session_token,
        since: 0,
      };
      saveClientData(d);
    })();

    addOrder({
      orderKey: data.order_key,
      style: payload.style,
      count: payload.photos_count,
      launch: payload.launch_now,
      price: payload.price_rub,
    });

    const _rem =
      payload.photos_count !== payload.launch_now
        ? `<small class="order-receipt__aside"> / ${payload.photos_count} \u00b7 \u043e\u0441\u0442\u0430\u0442\u043e\u043a \u2192 \u0431\u0430\u043b\u0430\u043d\u0441</small>`
        : "";
    const _pay =
      payload.price_rub > 0
        ? `${payload.price_rub}\u202f\u20BD`
        : "\u0421 \u0431\u0430\u043b\u0430\u043d\u0441\u0430";
    addMsg(
      "bot",
      `<div class="order-receipt">` +
        `<div class="order-receipt__hdr">\u2705 \u0417\u0430\u043a\u0430\u0437 \u043f\u0440\u0438\u043d\u044f\u0442</div>` +
        `<div class="order-receipt__rows">` +
        `<div class="order-receipt__row"><span>\uD83C\uDFA8 \u0421\u0442\u0438\u043b\u044c</span><b>${payload.style}</b></div>` +
        `<div class="order-receipt__row"><span>\uD83D\uDCF7 \u0424\u043e\u0442\u043e</span><b>${payload.launch_now}${_rem}</b></div>` +
        `<div class="order-receipt__row"><span>\uD83D\uDCB3 \u041e\u043f\u043b\u0430\u0442\u0430</span><b>${_pay}</b></div>` +
        `</div>` +
        `<div class="order-receipt__key">` +
        `<div class="order-receipt__key-lbl">\uD83D\uDD11 \u041a\u043e\u0434 \u0437\u0430\u043a\u0430\u0437\u0430</div>` +
        `<div class="order-receipt__key-row"><code class="order-receipt__code">${data.order_key}</code>` +
        `<button class="order-receipt__copy" onclick="window._copyOrderKey('${data.order_key}', this)">\uD83D\uDCCB \u0421\u043a\u043e\u043f\u0438\u0440\u043e\u0432\u0430\u0442\u044c</button></div>` +
        `<p class="order-receipt__hint">\u0421\u043e\u0445\u0440\u0430\u043d\u0438 \u043a\u043e\u0434 \u2014 \u043e\u043d \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u0442 \u0437\u0430\u043a\u0430\u0437 \u043f\u0440\u0438 \u043b\u044e\u0431\u044b\u0445 \u0432\u043e\u043f\u0440\u043e\u0441\u0430\u0445</p>` +
        `</div>` +
        `<p class="order-receipt__wait">\u23F3 \u0410\u0441\u0441\u0438\u0441\u0442\u0435\u043d\u0442 \u043f\u0440\u0438\u0448\u043b\u0451\u0442 \u0433\u043e\u0442\u043e\u0432\u043e\u0435 \u0444\u043e\u0442\u043e \u0441\u044e\u0434\u0430. \u041e\u0431\u044b\u0447\u043d\u043e 3\u201315 \u043c\u0438\u043d\u0443\u0442.</p>` +
        `</div>`,
    );

    // Upload photos in background after showing receipt
    if (chatState.photos.length) {
      addMsg("bot", `📤 Загружаю твои фото…`);
      try {
        const fd = new FormData();
        fd.append("order_key", data.order_key);
        fd.append("session_token", data.session_token);
        chatState.photos.forEach((f) =>
          fd.append("photos", f, f.name || "photo.jpg"),
        );
        await fetch(`${API_BASE}/api/orders/photos`, {
          method: "POST",
          body: fd,
        });
      } catch (err) {
        console.warn("Photo upload failed:", err);
        addMsg(
          "bot",
          `⚠️ Фото не удалось загрузить. Нажми на <strong>скрепку 📎</strong> внизу и прикрепи их ещё раз — ` +
            `заказ <code>${data.order_key}</code> уже создан.`,
        );
      }
    }

    // Receipt verification — when admin enabled it in /crm, ask the client to
    // send a payment-receipt screenshot. Otherwise (trust-mode) we just show
    // the regular "wait for result" buttons and start polling.
    if (data.payment_verify_enabled && payload.payment_method === "card") {
      askForPaymentReceipt(data.order_key, data.session_token);
    } else {
      setOpts([
        { l: "📸 Новый заказ", action: "newOrder()" },
        { l: "📱 Открыть бота", action: `window.open('${BOT_URL}', '_blank')` },
      ]);
    }
    chatState.step = STEP_WAITING_RESULT;

    // Start polling for results
    startResultPolling(data.order_key, data.session_token);
  } catch (err) {
    hideTyping();
    console.error("Order failed:", err);
    addMsg(
      "bot",
      `📩 Заявка сохранена локально — API временно недоступен.<br>` +
        `Для завершения заказа перейди в Telegram-бота:<br>` +
        `<a href="${BOT_URL}" target="_blank" class="chat-link">→ @neiro_whodg_bot</a>`,
    );
    setOpts([
      {
        l: "📱 Открыть бота",
        action: `window.open('${BOT_URL}', '_blank')`,
        h: true,
      },
    ]);
  }
}

/* ── Payment-receipt verification (admin /crm toggleable) ──
 * After the order is submitted with payment_verify_enabled=true the chat asks
 * the client to attach a screenshot of the bank transfer. The file is sent to
 * POST /api/orders/{key}/receipt and forwarded to the CRM as a reply to the
 * order card so admin can press ✅/❌. The whole flow is optional from the
 * client's side — they can also tap "Без чека (на доверии)" and the trust-mode
 * resumes (admin will manually verify on their side).
 */
function askForPaymentReceipt(orderKey, sessionToken) {
  const inputId = `receiptUpload_${orderKey}`;
  addMsg(
    "bot",
    `<div class="receipt-prompt">` +
      `<b>📸 Пришли скрин чека</b> — живой ассистент сверит буквально за минуту, и заказ сразу уйдёт в работу 🚀<br>` +
      `<small>Без скрина: оплата всё равно будет проверена, но дольше.</small><br>` +
      `<label class="receipt-prompt__btn" for="${inputId}">📎 Прикрепить скрин</label>` +
      `<input id="${inputId}" type="file" accept="image/*" hidden ` +
      `onchange="window._sendReceipt('${orderKey}', '${sessionToken}', this)">` +
      `</div>`,
  );
  setOpts([
    { l: "⏭ Без чека (на доверии)", action: `window._skipReceipt()` },
    { l: "📱 Открыть бота", action: `window.open('${BOT_URL}', '_blank')` },
  ]);
}

window._sendReceipt = async function (orderKey, sessionToken, input) {
  const file = input?.files?.[0];
  if (!file) return;
  hideOpts();
  addMsg("user", `📎 Скрин чека: ${file.name}`);
  showTyping();
  try {
    const fd = new FormData();
    fd.append("session_token", sessionToken);
    fd.append("receipt", file, file.name || "receipt.jpg");
    const resp = await fetch(
      `${API_BASE}/api/orders/${encodeURIComponent(orderKey)}/receipt`,
      {
        method: "POST",
        body: fd,
      },
    );
    const data = await resp.json().catch(() => ({ ok: false }));
    hideTyping();
    if (!data.ok) throw new Error(data.error || "upload_failed");
    addMsg(
      "bot",
      `✅ Чек получен — передал ассистенту на проверку. Как только подтвердит — твой заказ уйдёт в работу (обычно минуты).`,
    );
  } catch (err) {
    hideTyping();
    console.warn("Receipt upload failed:", err);
    addMsg(
      "bot",
      `⚠️ Не удалось отправить чек. Можно попробовать ещё раз или продолжить без скрина — ` +
        `ассистент всё равно перепроверит оплату вручную.`,
    );
  }
  setOpts([
    { l: "📸 Новый заказ", action: "newOrder()" },
    { l: "📱 Открыть бота", action: `window.open('${BOT_URL}', '_blank')` },
  ]);
};

window._skipReceipt = function () {
  hideOpts();
  addMsg("user", "Без чека (на доверии)");
  addMsg(
    "bot",
    `Окей — запустим на доверии. Как только ассистент увидит платёж на своей стороне — твой заказ сразу встанет в очередь ✨`,
  );
  setOpts([
    { l: "📸 Новый заказ", action: "newOrder()" },
    { l: "📱 Открыть бота", action: `window.open('${BOT_URL}', '_blank')` },
  ]);
};

/* ── Result polling (long-poll, 20s windows) ── */
function startResultPolling(orderKey, sessionToken, sinceIdx = 0) {
  stopResultPolling();
  pollController = {
    orderKey,
    sessionToken,
    since: Math.max(0, sinceIdx | 0),
    stopped: false,
  };
  _pollLoop();
}
function stopResultPolling() {
  if (pollController) pollController.stopped = true;
  pollController = null;
}
async function _pollLoop() {
  const ctl = pollController;
  if (!ctl || ctl.stopped) return;
  try {
    const url = `${API_BASE}/api/orders/${encodeURIComponent(ctl.orderKey)}/result?session_token=${encodeURIComponent(ctl.sessionToken || "")}&since=${ctl.since}`;
    const resp = await fetch(url, { method: "GET" });
    if (resp.ok) {
      const data = await resp.json();
      if (data.ok && Array.isArray(data.items) && data.items.length) {
        data.items.forEach(renderDeliverable);
        ctl.since = data.since; // ← advance poll cursor (fixes infinite repeat)
        chatState.sinceIdx = data.since;
        // Persist the cursor so reopening the tab doesn't re-render photos.
        // Update persistent fallback cursor too.
        (() => {
          const d = getClientData();
          if (d.activeOrder) {
            d.activeOrder.since = data.since;
            saveClientData(d);
          }
        })();
        _saveChatHistory();
      }
      // Terminal status: the order is fully delivered or closed by the
      // assistant — stop polling so the chat transitions out of the
      // STEP_WAITING_RESULT step cleanly (see renderDeliverable for photo
      // handling).  Text-only closures are rare but we still want to
      // exit the loop so new typed messages don't hit the old order.
      if (
        data.ok &&
        data.status &&
        (data.status === "delivered" || data.status === "closed")
      ) {
        if (chatState.step === STEP_WAITING_RESULT) {
          _markSessionDone();
        }
        return;
      }
    }
  } catch (e) {
    // Swallow, retry after small delay
  }
  if (!ctl.stopped) setTimeout(_pollLoop, 800);
}

/* Terminate the current web-order session: stop polling, keep the delivered
 * order_key around only for thanks/feedback, and switch the chat into a
 * "what next?" idle state so user-typed messages don't hit the old order. */
function _markSessionDone() {
  stopResultPolling();
  const doneKey = chatState.orderKey;
  chatState.step = STEP_SESSION_DONE;
  chatState.lastDeliveredKey = doneKey;
  chatState.orderKey = null;
  chatState.sessionToken = null;
  chatState.sinceIdx = 0;
  chatState.photosDelivered = 0;
  // Clear persistent active order fallback — session is complete.
  (() => {
    const d = getClientData();
    delete d.activeOrder;
    saveClientData(d);
  })();
  _saveChatHistory();
  // Only add the closing prompt once per session.
  if (!document.getElementById("__session_done_banner")) {
    const msgs = document.getElementById(CHAT_MESSAGES_ID);
    const el = document.createElement("div");
    el.className = "chat-msg bot";
    el.id = "__session_done_banner";
    el.innerHTML =
      "✅ <strong>Все фото доставлены!</strong> Спасибо за заказ 💫<br>" +
      "<em>Понравилось? Оставь реакцию выше. Хочешь ещё — жми кнопку 👇</em>";
    msgs.appendChild(el);
    msgs.scrollTo({ top: msgs.scrollHeight, behavior: "smooth" });
  }
  setOpts([
    { l: "🔥 Заказать ещё", action: "newOrder()", h: true },
    { l: "📱 Открыть бота", action: `window.open('${BOT_URL}', '_blank')` },
  ]);
}

function renderDeliverable(item) {
  if (item.type === "photo" && item.data_b64) {
    chatState.photosDelivered = (chatState.photosDelivered || 0) + 1;
    const photoNum = chatState.photosDelivered;
    const totalExpected = chatState.launchNow || 1;
    const src = `data:${item.mime || "image/jpeg"};base64,${item.data_b64}`;
    const orderTag =
      chatState.orderKey || chatState.lastDeliveredKey || "photo";
    const counterHtml =
      totalExpected > 1
        ? `<div style="margin-bottom:4px;opacity:.7">📷 Фото ${photoNum} из ${totalExpected}</div>`
        : "";
    const el = addMsg(
      "bot",
      counterHtml +
        `🎁 <strong>Готово! Твоё фото:</strong>` +
        `<img class="delivered-photo" src="${src}" alt="Твоё AI-фото"/>` +
        (item.caption
          ? `<div style="margin-top:6px"><em>${escapeHtml(item.caption)}</em></div>`
          : "") +
        `<a href="${src}" download="dg-neiro-${orderTag}-${photoNum}.jpg" class="chat-link" style="display:inline-block;margin-top:8px">⬇ Скачать оригинал</a>`,
    );
    // Feedback row — the key gets captured NOW before _markSessionDone wipes it.
    const fb = document.createElement("div");
    fb.className = "chat-feedback";
    fb.dataset.orderKey =
      chatState.orderKey || chatState.lastDeliveredKey || "";
    fb.innerHTML = `
      <button onclick="sendFeedback('like', this.parentElement.dataset.orderKey)">🧡 Зашло</button>
      <button onclick="sendFeedback('dislike', this.parentElement.dataset.orderKey)">🍋 Не зашло</button>
    `;
    el.appendChild(fb);
    _saveChatHistory();
    // DO NOT call _markSessionDone() here — let the poll loop handle it
    // based on the backend 'delivered' status (which fires only after ALL
    // expected photos have been sent). This fixes the bug where multi-photo
    // orders closed after the first photo.
  } else if (item.type === "text" && item.text) {
    addMsg(
      "bot",
      `<strong>Ассистент:</strong><br>${escapeHtml(item.text).replace(/\n/g, "<br>")}`,
    );
  }
}

window.sendFeedback = async function (verdict, explicitKey) {
  const orderKey =
    explicitKey || chatState.lastDeliveredKey || chatState.orderKey;
  if (!orderKey) return;
  addMsg("user", verdict === "like" ? "🧡 Зашло" : "🍋 Не зашло");
  try {
    await fetch(`${API_BASE}/api/orders/feedback`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ order_key: orderKey, verdict }),
    });
  } catch {}
  if (verdict === "like") {
    addMsg("bot", `💫 Кайф! Спасибо — это важно.`);
  } else {
    addMsg(
      "bot",
      `Жаль, что не зашло 🥺<br>` +
        `<b>Напиши сюда парой слов, что именно</b> — ассистент увидит сообщение в паре с этим кадром и быстро вернётся с переделкой. ` +
        `Если облажались мы — переделаем бесплатно.`,
    );
  }
  // After feedback, show 'order more' if session is done
  if (chatState.step === STEP_SESSION_DONE) {
    setOpts([
      { l: "🔥 Заказать ещё", action: "newOrder()", h: true },
      { l: "📱 Открыть бота", action: `window.open('${BOT_URL}', '_blank')` },
    ]);
  }
};

function escapeHtml(s) {
  return (s || "").replace(
    /[&<>"']/g,
    (m) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        m
      ],
  );
}

window.newOrder = function () {
  stopResultPolling();
  resetState();
  showStyles();
};

// Persistent "🔄 new order" button in the chat header.
// Solves the "иногда кнопки нет, чинится cookie clearing" bug — this entry
// point is ALWAYS visible regardless of which dead-end state the chat is in.
// Confirms before discarding an in-flight order so accidental clicks don't
// nuke a paid-but-pending or photo-uploaded draft.
window.restartChat = function () {
  const hasActiveDraft =
    chatState &&
    chatState.step &&
    chatState.step !== "init" &&
    chatState.step !== STEP_SESSION_DONE;
  if (hasActiveDraft) {
    const ok = window.confirm(
      "Начать новый заказ? Текущий черновик будет сброшен.",
    );
    if (!ok) return;
  }
  stopResultPolling();
  resetState();
  showWelcome();
};

window.cancelOrder = function () {
  stopResultPolling();
  resetState();
  addMsg("user", "Отменить");
  setTimeout(() => {
    addMsg("bot", "Заказ отменён. Попробуем снова? 😊");
    setOpts([{ l: "📸 Начать съёмку", action: "showStyles()", h: true }]);
  }, 300);
};

/* ── Back navigation helpers ── */
window.goBackToWelcome = function () {
  hideOpts();
  hideUpload();
  delete chatState._useBalanceAfterPhotos;
  addMsg("user", "← Назад");
  chatState.step = "init";
  setTimeout(() => showWelcome(), 250);
};
window.goBackToStyles = function () {
  hideOpts();
  hideUpload();
  addMsg("user", "← Другой стиль");
  chatState.style = null;
  chatState.styleDesc = null;
  chatState.step = "choosing_style";
  setTimeout(() => {
    const popularNames = Array.from(POPULAR_STYLE_CODES)
      .map((c) => STYLES_LIST.find((s) => s.code === c)?.name)
      .filter(Boolean);
    addMsg("bot", `🎨 <strong>Выбери стиль</strong>` + buildStylesGrid());
    setOpts([
      { l: "✍️ Свой сценарий", action: "onCustomStyle()" },
      { l: "← Назад", action: "goBackToWelcome()", back: true },
    ]);
  }, 250);
};
window.goBackToPhotos = function () {
  hideOpts();
  addMsg("user", "← Назад к фото");
  chatState.mode = null;
  chatState.tariffCode = null;
  chatState.photosCount = 1;
  chatState.launchNow = 1;
  chatState.priceRub = 100;
  addMsg(
    "bot",
    `Прикрепи <strong>1–3 своих фото</strong> 👇<br><em>Одного хорошего портрета достаточно; 2–3 ракурса помогут точнее сохранить лицо.</em>`,
  );
  showUpload();
  setOpts([{ l: "← Другой стиль", action: "goBackToStyles()", back: true }]);
  chatState.step = "uploading_photos";
};
window.goBackToPricing = function () {
  hideOpts();
  addMsg("user", "← Другой тариф");
  chatState.mode = null;
  chatState.tariffCode = null;
  chatState.photosCount = 1;
  chatState.launchNow = 1;
  chatState.priceRub = 100;
  chatState.payTimer = null;
  chatState.step = "choosing_price";
  setTimeout(() => showPricing(), 250);
};

window.copyCard = function () {
  navigator.clipboard.writeText(CARD_NUMBER).then(() => {
    document.querySelectorAll(".chat-copy-btn").forEach((b) => {
      b.textContent = "✅ Скопировано!";
      setTimeout(() => {
        b.textContent = "📋 Скопировать номер";
      }, 2000);
    });
  });
};

/* ── Chat text input ── */
function sendChatMsg() {
  const input = document.getElementById("chatInput");
  const val = input.value.trim();
  if (!val) return;
  addMsg("user", escapeHtml(val));
  input.value = "";

  if (chatState.step === "entering_order_key") {
    window.resumeOrderByKey(val);
    return;
  }

  if (chatState.step === "collecting_wishes") {
    chatState.wishes = val;
    hideOpts();
    chatState.step = "optional_contact";
    setTimeout(() => showOptionalContact(), 300);
    return;
  }

  if (chatState.step === "collecting_contact") {
    chatState.contact = val;
    chatState.name = val;
    hideOpts();
    setTimeout(() => submitFinalOrder(), 300);
    return;
  }

  if (chatState.step === STEP_WAITING_RESULT && chatState.orderKey) {
    // Forward as text to CRM via feedback-note — only while the current order
    // is still active (not yet delivered or closed).
    (async () => {
      try {
        await fetch(`${API_BASE}/api/orders/feedback`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            order_key: chatState.orderKey,
            verdict: "like",
            note: val,
          }),
        });
      } catch {}
    })();
    addMsg("bot", `<em>Передал сообщение ассистенту 📩</em>`);
    return;
  }

  // Session is done (previous order delivered/closed) — don't attach user text
  // to the stale order_key anymore. Gently steer toward a fresh order.
  if (chatState.step === STEP_SESSION_DONE) {
    setTimeout(() => {
      addMsg("bot", `Прошлый заказ завершён. Хочешь ещё? 👇`);
      setOpts([
        { l: "🔥 Заказать ещё", action: "newOrder()", h: true },
        { l: "📱 Открыть бота", action: `window.open('${BOT_URL}', '_blank')` },
      ]);
    }, 200);
    return;
  }

  const lo = val.toLowerCase();
  if (/стил|style|какие|направлен/i.test(lo)) {
    showStyles();
    return;
  }
  if (/заказ|order|оформ|купить|хочу|начать|съёмк/i.test(lo)) {
    showStyles();
    return;
  }

  setTimeout(() => {
    addMsg("bot", `Нажми кнопку ниже, чтобы начать 👇`);
    setOpts([{ l: "📸 Начать съёмку", action: "showStyles()", h: true }]);
  }, 300);
}
window.sendChatMsg = sendChatMsg;

/* ══════════════════════════════════════════
   CHAT OPEN / CLOSE
══════════════════════════════════════════ */
let chatInitialized = false;

function _openChatInternal(opts) {
  const startWithStyle =
    opts && typeof opts === "object" ? opts.startWithStyle : null;
  document.getElementById("chatModal").classList.add("open");
  document.getElementById("chatOverlay").classList.add("open");
  document.body.style.overflow = "hidden";
  // Stop the idle hint once the user engages with the chat.
  document.getElementById("chatFab")?.classList.remove("has-hint");
  document.getElementById("__fab_hint")?.remove();
  if (!chatInitialized) {
    chatInitialized = true;
    // Try to restore previous chat session
    const restored = _restoreChatHistory();
    if (!restored) {
      // No chat history — check if there is a persistent active order
      // (covers case where chat history expired but order was still in flight).
      const _cd = getClientData();
      if (_cd.activeOrder && _cd.activeOrder.key) {
        const ao = _cd.activeOrder;
        chatState.step = STEP_WAITING_RESULT;
        chatState.orderKey = ao.key;
        chatState.sessionToken = ao.token;
        chatState.sinceIdx = ao.since || 0;
        addMsg(
          "bot",
          `🔄 <strong>Нашёл твой незавершённый заказ</strong> — проверяю результат…<br>` +
            `<em>Если он уже готов, фото появятся ниже.</em>`,
        );
        setOpts([
          { l: "📸 Новый заказ", action: "newOrder()" },
          {
            l: "📱 Открыть бота",
            action: `window.open('${BOT_URL}', '_blank')`,
          },
        ]);
        startResultPolling(ao.key, ao.token, ao.since || 0);
      } else if (
        startWithStyle &&
        STYLES_LIST.find((s) => s.code === startWithStyle)
      ) {
        // User already picked a style on the landing page — jump straight
        // to onStylePick instead of showing the welcome + style picker.
        chatState.step = "choosing_style";
        setTimeout(() => window.onStylePick(startWithStyle), 250);
      } else {
        showWelcome();
      }
    } else {
      // Scroll to bottom of restored messages
      const msgs = document.getElementById(CHAT_MESSAGES_ID);
      if (msgs) msgs.scrollTop = msgs.scrollHeight;
      // Show appropriate options based on restored state
      if (chatState.step === STEP_WAITING_RESULT) {
        setOpts([
          { l: "📸 Новый заказ", action: "newOrder()" },
          {
            l: "📱 Открыть бота",
            action: `window.open('${BOT_URL}', '_blank')`,
          },
        ]);
      } else if (chatState.step === STEP_SESSION_DONE) {
        setOpts([
          { l: "🔥 Заказать ещё", action: "newOrder()", h: true },
          {
            l: "📱 Открыть бота",
            action: `window.open('${BOT_URL}', '_blank')`,
          },
        ]);
      }
    }
  }
}
function closeChat() {
  document.getElementById("chatModal").classList.remove("open");
  document.getElementById("chatOverlay").classList.remove("open");
  document.body.style.overflow = "";
}
window.closeChat = closeChat;

/* ══════════════════════════════════════════
   BALANCE SYNC on load (from server)
══════════════════════════════════════════ */
async function syncBalance() {
  try {
    const r = await fetch(
      `${API_BASE}/api/balance?session=${encodeURIComponent(getSession())}`,
    );
    if (r.ok) {
      const d = await r.json();
      if (typeof d.balance === "number") setBalance(d.balance);
    }
  } catch {}
}

/* ══════════════════════════════════════════
   INIT
══════════════════════════════════════════ */
document.addEventListener("DOMContentLoaded", () => {
  initRain();
  initSpring();
  initAmbientBlobs();
  initNav();
  initSlider();
  initStyleCards();
  initReveal();
  initHeroHints();
  initFaq();
  syncFooterYear();
  syncBalance();
  showCookieConsent();
  initChatFabHint();
  // Final pass: convert every native emoji on the page to Twemoji SVG.
  // Twemoji's CDN script has `defer` so it has finished loading by now.
  window.applyTwemoji?.(document.body);
});

/* ══════════════════════════════════════════
   IDLE ASSISTANT HINT
   Pops once per tab after the user has been on the page for a while
   without opening the chat — to make sure they know the assistant is
   right here (part of the onboarding task).
══════════════════════════════════════════ */
function initChatFabHint() {
  const HINT_KEY = "dg_neiro_fab_hint_shown";
  const fab = document.getElementById("chatFab");
  if (!fab) return;
  if (sessionStorage.getItem(HINT_KEY)) return;

  let scheduled = false;
  const schedule = () => {
    if (scheduled) return;
    scheduled = true;
    setTimeout(() => {
      // Don't annoy if the chat is already open.
      if (document.getElementById("chatModal")?.classList.contains("open"))
        return;
      if (sessionStorage.getItem(HINT_KEY)) return;
      sessionStorage.setItem(HINT_KEY, "1");
      fab.classList.add("has-hint");
      const tip = document.createElement("div");
      tip.id = "__fab_hint";
      tip.className = "chat-fab-hint";
      tip.innerHTML = "✨ Создай AI-фото за пару минут · поддержка 24/7";
      fab.appendChild(tip);
      window.applyTwemoji?.(tip);
      setTimeout(() => {
        tip.classList.add("is-fading");
        setTimeout(() => {
          tip.remove();
          fab.classList.remove("has-hint");
        }, 600);
      }, 7000);
    }, 22000);
  };
  // Only trigger once the user has shown intent to explore (scroll or hover).
  window.addEventListener("scroll", schedule, { passive: true, once: false });
  window.addEventListener("mousemove", schedule, {
    passive: true,
    once: false,
  });
  window.addEventListener("touchstart", schedule, {
    passive: true,
    once: false,
  });
}

/* ══════════════════════════════════════════
   COOKIE / LOCAL STORAGE CONSENT
══════════════════════════════════════════ */
function showCookieConsent() {
  if (localStorage.getItem(COOKIE_CONSENT_KEY)) return;
  const bar = document.createElement("div");
  bar.className = "cookie-bar";
  bar.innerHTML =
    "<span>🍪 Мы используем localStorage для сессии и истории заказов. " +
    'Подробности — в <a href="cookies.html">Политике cookie</a> и ' +
    '<a href="privacy.html">Согласии на обработку данных</a>.</span>' +
    '<button class="cookie-ok" onclick="acceptCookies()">OK</button>';
  document.body.appendChild(bar);
  window.applyTwemoji?.(bar);
}
window.acceptCookies = function () {
  localStorage.setItem(COOKIE_CONSENT_KEY, "1");
  document.querySelector(".cookie-bar")?.remove();
};

function syncFooterYear() {
  const el = document.getElementById("footerYear");
  if (el) el.textContent = new Date().getFullYear();
}
