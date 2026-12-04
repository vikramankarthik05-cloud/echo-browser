(() => {
  // The home page comes from Django (settings.HOME_URL) via the data-home attribute.
  const HOME = document.body.dataset.home || "https://www.amazon.in/";

  const $ = id => document.getElementById(id);
  const frame = $("frame"), urlBox = $("url"), progress = $("progress");
  const searchEngineSelect = $("searchEngine");
  const pillBtns = document.querySelectorAll(".pill-btn");
  const pages = []; let idx = -1; let zoom = 1; const bookmarks = new Set(); let noticeTimer;

  // Search Engine URL templates
  const ENGINES = {
    amazon: q => `https://www.amazon.in/s?k=${encodeURIComponent(q)}`,
    google: q => `https://www.google.com/search?q=${encodeURIComponent(q)}`,
    bing: q => `https://www.bing.com/search?q=${encodeURIComponent(q)}`,
    duckduckgo: q => `https://duckduckgo.com/?q=${encodeURIComponent(q)}`,
    wikipedia: q => `https://en.wikipedia.org/w/index.php?search=${encodeURIComponent(q)}`,
    youtube: q => `https://www.youtube.com/results?search_query=${encodeURIComponent(q)}`,
  };

  let currentEngine = "amazon";

  function setEngine(engineKey, triggerSearch = false) {
    if (!ENGINES[engineKey]) return;
    currentEngine = engineKey;
    if (searchEngineSelect) searchEngineSelect.value = engineKey;
    pillBtns.forEach(btn => {
      btn.classList.toggle("active", btn.dataset.engine === engineKey);
    });

    // If there is an active search term or URL in the address box, re-search with the chosen provider
    if (triggerSearch) {
      const curInput = urlBox.value.trim();
      if (curInput) {
        // Strip existing search engine domain if user had already searched something
        const queryMatch = curInput.match(/[?&](?:q|k|search_query|search)=([^&]+)/i);
        const term = queryMatch ? decodeURIComponent(queryMatch[1].replace(/\+/g, " ")) : curInput;
        load(ENGINES[currentEngine](term));
      }
    }
  }

  function normalize(input) {
    const v = input.trim();
    if (!v) return HOME;
    if (/^https?:\/\//i.test(v)) return v;

    // Support quick bang / prefix shortcuts:
    // !a shoes (Amazon), !g shoes (Google), !b shoes (Bing), !d shoes (DuckDuckGo), !w shoes (Wikipedia), !yt shoes (YouTube)
    const bangMatch = v.match(/^!([a-z]+)\s+(.+)$/i);
    if (bangMatch) {
      const prefix = bangMatch[1].toLowerCase();
      const query = bangMatch[2].trim();
      const map = {
        a: "amazon", amazon: "amazon",
        g: "google", google: "google",
        b: "bing", bing: "bing",
        d: "duckduckgo", ddg: "duckduckgo", duckduckgo: "duckduckgo",
        w: "wikipedia", wiki: "wikipedia",
        yt: "youtube", youtube: "youtube"
      };
      if (map[prefix]) {
        setEngine(map[prefix], false);
        return ENGINES[map[prefix]](query);
      }
    }

    // Direct domain (e.g. amazon.com, google.com, example.org)
    if (/^[\w-]+(\.[\w-]+)+(\/.*)?$/.test(v) && !/\s/.test(v)) {
      return "https://" + v;
    }

    // Use current search engine
    const engineFn = ENGINES[currentEngine] || ENGINES.amazon;
    return engineFn(v);
  }

  // Extract display name from URL (e.g. "https://www.amazon.in/..." -> "amazon")
  function siteName(url) {
    try {
      const host = new URL(url).hostname.replace(/^www\./, "");
      const parts = host.split(".");
      if (parts.length >= 3 && ["co", "com", "ac", "org", "gov", "edu", "net"].includes(parts[parts.length - 2])) {
        return parts[parts.length - 3];
      }
      return parts.length >= 2 ? parts[parts.length - 2] : parts[0];
    } catch (e) {
      return "new tab";
    }
  }

  function updateUI() {
    $("back").disabled = idx <= 0;
    $("fwd").disabled = idx >= pages.length - 1;
    const cur = pages[idx];
    urlBox.value = cur ? cur.replace(/^https?:\/\//, "") : "";
    $("star").classList.toggle("on", bookmarks.has(cur));
    $("noticeLink").href = cur || HOME;

    const name = cur ? siteName(cur) : "amazon";
    $("tabname").textContent = name;
    document.title = `${name} - Browser`;

    // Highlight matching engine pill if currently on a known search engine
    if (cur) {
      for (const [key] of Object.entries(ENGINES)) {
        if (cur.toLowerCase().includes(key)) {
          setEngine(key, false);
          break;
        }
      }
    }
  }

  function load(url, push = true) {
    if (push) { pages.splice(idx + 1); pages.push(url); idx = pages.length - 1; }
    frame.src = url;
    updateUI();
    progress.style.opacity = 1; progress.style.width = "70%";
    clearTimeout(noticeTimer);
    noticeTimer = setTimeout(() => $("notice").classList.add("show"), 3500);
  }

  frame.addEventListener("load", () => {
    progress.style.width = "100%";
    setTimeout(() => { progress.style.opacity = 0; progress.style.width = "0"; }, 300);
  });

  function setZoom(z) {
    zoom = Math.min(2, Math.max(0.5, z));
    frame.style.transform = `scale(${zoom})`;
    frame.style.width = frame.style.height = `${100 / zoom}%`;
    $("zlabel").textContent = Math.round(zoom * 100) + "%";
  }

  // Event Listeners for Search Switchers
  if (searchEngineSelect) {
    searchEngineSelect.addEventListener("change", e => {
      setEngine(e.target.value, true);
    });
  }

  pillBtns.forEach(btn => {
    btn.addEventListener("click", () => {
      setEngine(btn.dataset.engine, true);
    });
  });

  urlBox.addEventListener("keydown", e => {
    if (e.key === "Enter") {
      load(normalize(urlBox.value));
      urlBox.blur();
    }
  });

  urlBox.addEventListener("focus", () => urlBox.select());
  $("back").onclick = () => { if (idx > 0) { idx--; load(pages[idx], false); } };
  $("fwd").onclick = () => { if (idx < pages.length - 1) { idx++; load(pages[idx], false); } };
  $("reload").onclick = () => load(pages[idx] || HOME, false);
  $("home").onclick = () => load(HOME);
  $("ext").onclick = () => window.open(pages[idx] || HOME, "_blank", "noopener");
  $("zin").onclick = () => setZoom(zoom + 0.1);
  $("zout").onclick = () => setZoom(zoom - 0.1);
  $("star").onclick = () => { const c = pages[idx]; bookmarks.has(c) ? bookmarks.delete(c) : bookmarks.add(c); updateUI(); };
  $("noticeClose").onclick = () => $("notice").classList.remove("show");

  document.addEventListener("keydown", e => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "l") {
      e.preventDefault();
      urlBox.focus();
    }
  });

  // Support opening specific URL from bookmarks or query param
  const params = new URLSearchParams(window.location.search);
  const initialUrl = params.get("url") || HOME;
  load(initialUrl);
})();
