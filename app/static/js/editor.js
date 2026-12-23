// The editor: the same phone as the public site, built from the same classes,
// with the text editable in place. All text goes in through value/textContent,
// never innerHTML.
(() => {
  "use strict";

  const data = JSON.parse(document.getElementById("content-data").textContent);
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const screen = document.querySelector(".screen");
  const home = document.getElementById("home");
  const homebar = screen.querySelector(".homebar");
  const statusLine = document.getElementById("status");
  const saveButton = document.getElementById("save");
  const discardButton = document.getElementById("discard");

  const content = data.content;
  let version = data.version;
  let dirty = false;
  let edits = 0;
  let arranging = false; // "Edit" mode on the home screen: icons jiggle
  let openIndex = null; // which app is open
  let appWindow = null;
  let backdrop = null; // the open sheet
  let drag = null; // the icon being pressed or dragged

  const LAYOUTS = { timeline: "Dated entries", facts: "Label and text", text: "Note", profile: "Profile" };
  const ICONS = ["folder", "person", "briefcase", "cap", "terminal", "award", "globe", "headphones",
    "code", "network", "star", "book", "music", "gamepad", "camera", "heart", "wrench"];
  const COLORS = ["blue", "brown", "indigo", "black", "amber", "green", "plum", "teal", "red", "slate"];
  const WALLPAPERS = ["network", "graphite", "rings", "dunes"];

  // ---- small helpers --------------------------------------------------------

  function el(tag, props = {}, ...children) {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children.filter(Boolean));
    return node;
  }

  function glyph(name) {
    const namespace = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(namespace, "svg");
    const use = document.createElementNS(namespace, "use");
    svg.setAttribute("class", "glyph");
    svg.setAttribute("aria-hidden", "true");
    use.setAttribute("href", `#i-${name}`);
    svg.append(use);
    return svg;
  }

  function button(className, label, handler, ...children) {
    const node = el("button", { type: "button", className }, ...(children.length ? children : [label]));
    if (children.length) node.setAttribute("aria-label", label);
    node.addEventListener("click", handler);
    return node;
  }

  const appLabel = (section) => section.app_name || section.title || "Untitled";

  function setStatus(message, bad = false) {
    statusLine.textContent = message;
    statusLine.classList.toggle("bad", bad);
  }

  function setDirty(value) {
    dirty = value;
    saveButton.disabled = discardButton.disabled = !value;
  }

  function changed() {
    edits += 1;
    setDirty(true);
    setStatus("Unsaved changes");
  }

  function move(list, from, to) {
    list.splice(to, 0, ...list.splice(from, 1));
  }

  function grow(area) {
    area.style.height = "auto";
    area.style.height = `${area.scrollHeight + 2}px`;
  }

  // Text that looks like the public page and can be typed into.
  function editable(target, key, options) {
    const area = el("textarea", {
      className: `edit ${options.className || ""}`,
      rows: 1,
      placeholder: options.placeholder,
      value: target[key] || "",
    });
    area.setAttribute("aria-label", options.placeholder);
    area.addEventListener("input", () => {
      if (!options.multiline) area.value = area.value.replace(/\n/g, " ");
      target[key] = area.value;
      grow(area);
      changed();
      if (options.onInput) options.onInput();
    });
    if (!options.multiline) {
      area.addEventListener("keydown", (event) => {
        if (event.key === "Enter") { event.preventDefault(); area.blur(); }
      });
    }
    return area;
  }

  // One field per bullet: Enter adds the next, Backspace on an empty one removes it.
  function bullets(entry) {
    const box = el("div");
    const draw = (focus) => {
      const items = entry.bullets.map((text, i) => {
        const area = el("textarea", { className: "edit", rows: 1, value: text, placeholder: "Bullet point" });
        area.setAttribute("aria-label", "Bullet point");
        area.addEventListener("input", () => {
          area.value = area.value.replace(/\n/g, " ");
          entry.bullets[i] = area.value;
          grow(area);
          changed();
        });
        area.addEventListener("keydown", (event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            entry.bullets.splice(i + 1, 0, "");
            draw(i + 1);
          } else if (event.key === "Backspace" && !area.value) {
            event.preventDefault();
            entry.bullets.splice(i, 1);
            changed();
            draw(Math.max(0, i - 1));
          }
        });
        return el("li", {}, area);
      });
      box.replaceChildren(el("ul", { className: "edit-bullets" }, ...items),
        button("text-button", "+ Bullet point", () => {
          entry.bullets.push("");
          changed();
          draw(entry.bullets.length - 1);
        }));
      const areas = box.querySelectorAll("textarea");
      areas.forEach(grow);
      if (focus !== undefined && areas[focus]) areas[focus].focus();
    };
    entry.bullets = entry.bullets || [];
    draw();
    return box;
  }

  function itemTools(list, index, what) {
    const shift = (step) => { move(list, index, index + step); changed(); drawApp(); };
    const up = button("round", `Move ${what} up`, () => shift(-1), "↑");
    const down = button("round", `Move ${what} down`, () => shift(1), "↓");
    up.disabled = index === 0;
    down.disabled = index === list.length - 1;
    return el("div", { className: "item-tools" }, up, down,
      button("round delete", `Delete ${what}`, () => { list.splice(index, 1); changed(); drawApp(); }, "✕"));
  }

  function addLine(text, list, blank) {
    return button("add-line", text, () => { list.push(blank()); changed(); drawApp(); });
  }

  function contactFields(contact) {
    const toggle = (key, text) => {
      const box = el("input", { type: "checkbox", checked: contact[key] === true });
      box.addEventListener("change", () => { contact[key] = box.checked; changed(); drawHome(); });
      return el("label", {}, box, text);
    };
    return [
      editable(contact, "label", { className: "as-dt", placeholder: "Label", onInput: drawHome }),
      editable(contact, "value", { placeholder: "Text shown" }),
      editable(contact, "url", { className: "field-small", placeholder: "Link: https://, mailto: or tel:", onInput: drawHome }),
      el("div", { className: "toggles" }, toggle("web", "Website"), toggle("pdf", "PDF")),
    ];
  }

  const newContact = () => ({ label: "", value: "", url: "", web: true, pdf: true });

  // ---- home screen ----------------------------------------------------------

  function dockIcon(url) {
    if (url.startsWith("mailto:")) return "mail";
    if (url.startsWith("tel:")) return "handset";
    let host = "";
    try { host = new URL(url).hostname.replace(/^www\./, ""); } catch { /* still being typed */ }
    return { "linkedin.com": "badge", "github.com": "code", "youtube.com": "play" }[host] || "link";
  }

  function slot(list, index, tile, label, open) {
    const app = button("app", label, open, el("span", { className: tile.className }, glyph(tile.icon)),
      el("span", { className: "label", textContent: label }));
    const node = el("div", { className: "slot" }, app);
    node.dataset.list = list;
    node.dataset.index = index;
    return node;
  }

  function newTile(label, open) {
    return el("div", { className: "slot" }, button("app new", label, open,
      el("span", { className: "tile" }, glyph("plus")), el("span", { className: "label", textContent: label })));
  }

  // Changes classes only, so an icon being held stays in the page.
  function setArranging(on) {
    arranging = on;
    home.classList.toggle("arranging", on);
    const toggle = home.querySelector(".arrange-toggle");
    if (toggle) toggle.textContent = on ? "Done" : "Edit";
  }

  function drawHome() {
    screen.className = `screen wall-${content.home.wallpaper}`;

    const apps = content.sections.map((section, i) => {
      const node = slot("sections", i, { className: `tile tile-${section.color}`, icon: section.icon },
        appLabel(section), () => (arranging ? settingsSheet(i) : openApp(i)));
      node.append(button("badge", `Delete ${appLabel(section)}`, () => confirmDelete(i), "−"));
      return node;
    });

    const docked = content.contacts.map((contact, i) => [contact, i])
      .filter(([contact]) => contact.web && contact.url).slice(0, 4);
    const dock = docked.map(([contact, i]) => slot("contacts", i,
      { className: "tile", icon: dockIcon(contact.url) }, contact.label || "Contact", () => contactSheet(contact)));
    if (dock.length < 4) {
      dock.push(newTile("Add link", () => {
        const contact = newContact();
        content.contacts.push(contact);
        changed();
        contactSheet(contact);
      }));
    }

    const owner = el("header", { className: "owner" },
      editable(content.profile, "name", { className: "owner-name", placeholder: "Your name" }),
      editable(content.profile, "headline", { className: "owner-headline", placeholder: "Add a headline" }));
    const tools = el("div", { className: "home-tools" },
      button("", "Wallpaper", wallpaperSheet),
      button("arrange-toggle", "Edit", () => setArranging(!arranging)));
    tools.lang = "en";

    // Keep what is being typed in the home screen's own fields.
    const typing = home.contains(document.activeElement) && document.activeElement.tagName === "TEXTAREA";
    const header = typing ? home.querySelector(".owner") : owner;
    home.replaceChildren(tools, header,
      el("nav", { className: "apps" }, ...apps, newTile("Add app", addSheet)),
      el("nav", { className: "dock" }, ...dock));
    setArranging(arranging);
    home.querySelectorAll("textarea").forEach(grow);
  }

  // ---- an open app ------------------------------------------------------------

  function appBody(section) {
    const list = section.entries || (section.entries = []);
    if (section.kind === "profile") {
      const contacts = content.contacts;
      return [
        el("div", { className: "group" },
          editable(content.profile, "name", { className: "name", placeholder: "Your name", onInput: drawHome }),
          editable(content.profile, "headline", { className: "sub", placeholder: "Headline", onInput: drawHome }),
          editable(content.profile, "summary", { className: "prose", placeholder: "Summary (optional)", multiline: true })),
        ...contacts.map((contact, i) => el("div", { className: "group" },
          itemTools(contacts, i, "contact"), ...contactFields(contact))),
        addLine("+ Contact", contacts, newContact),
      ];
    }
    if (section.kind === "text") {
      return [el("div", { className: "group" },
        editable(section, "body", { className: "prose", placeholder: "Write something", multiline: true }),
        editable(section, "link_label", { placeholder: "Link text (optional)" }),
        editable(section, "link_url", { className: "field-small", placeholder: "Link: https://" }))];
    }
    if (section.kind === "facts") {
      return [
        ...list.map((entry, i) => el("div", { className: "group" },
          itemTools(list, i, "row"),
          editable(entry, "label", { className: "as-dt", placeholder: "Label" }),
          editable(entry, "text", { placeholder: "Text" }))),
        addLine("+ Row", list, () => ({ label: "", text: "" })),
      ];
    }
    return [
      ...list.map((entry, i) => el("article", { className: "group" },
        itemTools(list, i, "entry"),
        editable(entry, "title", { className: "as-h3", placeholder: "Title" }),
        editable(entry, "subtitle", { className: "sub", placeholder: "Organisation" }),
        editable(entry, "period", { className: "period", placeholder: "Dates" }),
        bullets(entry),
        editable(entry, "url", { className: "field-small", placeholder: "Link (optional): https://" }))),
      addLine("+ Entry", list, () => ({ title: "", subtitle: "", period: "", url: "", bullets: [] })),
    ];
  }

  function drawApp() {
    if (!appWindow) return;
    const section = content.sections[openIndex];
    const scroll = appWindow.querySelector(".scroll");
    const position = scroll.scrollTop;
    scroll.replaceChildren(
      editable(section, "title", { className: "title", placeholder: "App title", onInput: drawHome }),
      ...appBody(section));
    scroll.querySelectorAll("textarea").forEach(grow);
    scroll.scrollTop = position;
  }

  // The address bar holds which app is open, so the phone's Back button works.
  function openApp(index) {
    location.hash = `app-${index + 1}`;
  }

  function goHome() {
    if (openIndex === null) return;
    history.replaceState(null, "", location.pathname);
    sync();
  }

  function sync() {
    const match = location.hash.match(/^#app-(\d+)$/);
    const index = match && content.sections[match[1] - 1] ? match[1] - 1 : null;
    if (index === openIndex) return;

    if (appWindow) {
      const closing = appWindow;
      closing.classList.remove("open");
      closing.inert = true;
      setTimeout(() => closing.remove(), 380);
      appWindow = null;
    }
    openIndex = index;
    home.inert = index !== null;
    if (index === null) { drawHome(); return; }

    const back = el("a", { className: "back", href: "#home" }, glyph("back"), "Αρχική");
    const gear = button("round", "App settings", () => settingsSheet(openIndex), glyph("gear"));
    appWindow = el("section", { className: "window" },
      el("div", { className: "topline" }, back, gear), el("div", { className: "scroll" }));
    back.addEventListener("click", (event) => { event.preventDefault(); goHome(); });
    screen.insertBefore(appWindow, homebar);
    const tile = home.querySelector(`.slot[data-list="sections"][data-index="${index}"] .tile`);
    if (tile) {
      const from = tile.getBoundingClientRect();
      const frame = screen.getBoundingClientRect();
      appWindow.style.transformOrigin =
        `${from.left + from.width / 2 - frame.left}px ${from.top + from.height / 2 - frame.top}px`;
    }
    drawApp();
    appWindow.offsetWidth; // let the closed state apply before opening
    appWindow.classList.add("open");
    appWindow.querySelectorAll("textarea").forEach(grow);
    back.focus({ preventScroll: true });
  }

  // ---- sheets -------------------------------------------------------------------

  function closeSheet() {
    if (!backdrop) return;
    backdrop.remove();
    backdrop = null;
    home.inert = openIndex !== null;
    if (appWindow) appWindow.inert = false;
    drawHome();
    drawApp();
  }

  function showSheet(title, ...children) {
    const steady = backdrop && backdrop.dataset.title === title; // redrawn, not newly opened
    const scroll = steady ? backdrop.firstChild.scrollTop : 0;
    if (backdrop) backdrop.remove();
    const sheet = el("div", { className: "sheet", lang: "en" }, el("h2", { textContent: title }), ...children);
    sheet.setAttribute("role", "dialog");
    sheet.setAttribute("aria-label", title);
    backdrop = el("div", { className: steady ? "backdrop steady" : "backdrop" }, sheet);
    backdrop.dataset.title = title;
    backdrop.addEventListener("click", (event) => { if (event.target === backdrop) closeSheet(); });
    screen.insertBefore(backdrop, homebar);
    home.inert = true;
    if (appWindow) appWindow.inert = true;
    sheet.scrollTop = scroll;
  }

  const actions = (...buttons) => el("div", { className: "sheet-actions" }, ...buttons);

  function textInput(label, target, key, placeholder = "", max = 80) {
    const input = el("input", { type: "text", value: target[key] || "", placeholder, maxLength: max });
    input.addEventListener("input", () => { target[key] = input.value; changed(); drawHome(); });
    return el("label", {}, label, input);
  }

  function picker(label, values, current, choose, render) {
    return el("div", {},
      el("span", { className: "legend", textContent: label }),
      el("div", { className: "choices" }, ...values.map((value) => {
        const node = render(value, () => choose(value));
        node.setAttribute("aria-pressed", String(value === current));
        return node;
      })));
  }

  const iconPicker = (current, choose) => picker("Icon", ICONS, current, choose,
    (name, pick) => button("swatch icon-choice", name, pick, glyph(name)));
  const colorPicker = (current, choose) => picker("Colour", COLORS, current, choose,
    (name, pick) => button(`swatch tile-${name}`, name, pick, " "));

  function addSheet() {
    const draft = { title: "", kind: "timeline", icon: "folder", color: "blue" };
    const kinds = Object.keys(LAYOUTS)
      .filter((kind) => kind !== "profile" || !content.sections.some((s) => s.kind === "profile"));
    const draw = () => {
      const name = el("input", { type: "text", value: draft.title, maxLength: 80, placeholder: "e.g. Projects" });
      name.addEventListener("input", () => { draft.title = name.value; });
      const set = (key) => (value) => { draft[key] = value; draw(); };
      showSheet("Add app",
        el("label", {}, "Name", name),
        picker("What is inside", kinds, draft.kind, set("kind"),
          (kind, pick) => button("choice", LAYOUTS[kind], pick)),
        iconPicker(draft.icon, set("icon")),
        colorPicker(draft.color, set("color")),
        actions(button("button", "Cancel", closeSheet), button("button primary", "Add app", () => {
          content.sections.push({ ...draft, title: draft.title.trim() || "New app", app_name: "",
            entries: [], body: "", link_label: "", link_url: "" });
          changed();
          closeSheet();
          openApp(content.sections.length - 1);
        })));
    };
    draw();
  }

  function settingsSheet(index) {
    const section = content.sections[index];
    const set = (key) => (value) => { section[key] = value; changed(); drawHome(); settingsSheet(index); };
    const shift = (step) => {
      const wasOpen = openIndex !== null;
      move(content.sections, index, index + step);
      changed();
      if (wasOpen) {
        openIndex = index + step;
        history.replaceState(null, "", `#app-${openIndex + 1}`);
      }
      drawHome();
      settingsSheet(index + step);
    };
    const earlier = button("button", "Move earlier", () => shift(-1));
    const later = button("button", "Move later", () => shift(1));
    earlier.disabled = index === 0;
    later.disabled = index === content.sections.length - 1;
    showSheet("App settings",
      textInput("Name under the icon", section, "app_name", section.title, 18),
      iconPicker(section.icon, set("icon")),
      colorPicker(section.color, set("color")),
      actions(earlier, later),
      actions(button("button danger", "Delete app", () => confirmDelete(index)),
        button("button primary", "Done", closeSheet)));
  }

  function confirmDelete(index) {
    const section = content.sections[index];
    showSheet(`Delete “${appLabel(section)}”?`,
      el("p", { textContent: "The app and what is inside it go away when you save." }),
      actions(button("button", "Cancel", closeSheet), button("button danger", "Delete app", () => {
        goHome();
        content.sections.splice(index, 1);
        changed();
        closeSheet();
      })));
  }

  function contactSheet(contact) {
    showSheet("Link in the dock",
      textInput("Label", contact, "label", "Email", 40),
      textInput("Text shown in Profile", contact, "value", "", 160),
      textInput("Link", contact, "url", "https://, mailto: or tel:", 300),
      actions(
        button("button danger", "Remove", () => {
          content.contacts.splice(content.contacts.indexOf(contact), 1);
          changed();
          closeSheet();
        }),
        button("button primary", "Done", closeSheet)));
  }

  function wallpaperSheet() {
    showSheet("Wallpaper", picker("", WALLPAPERS, content.home.wallpaper,
      (name) => { content.home.wallpaper = name; changed(); drawHome(); wallpaperSheet(); },
      (name, pick) => button(`thumb wall-${name}`, name, pick, " ")),
    actions(button("button primary", "Done", closeSheet)));
  }

  // ---- dragging icons to a new place --------------------------------------------

  function startDrag() {
    const node = drag.node;
    drag.active = true;
    drag.ghost = el("div", { className: "ghost app" },
      ...[...node.querySelector(".app").children].map((child) => child.cloneNode(true)));
    document.body.append(drag.ghost);
    placeGhost(drag.x, drag.y);
    node.classList.add("dragging");
    setArranging(true);
  }

  function placeGhost(x, y) {
    drag.ghost.style.left = `${x}px`;
    drag.ghost.style.top = `${y}px`;
  }

  // Put the held icon where `over` is. The other icons move around it: the held one
  // must not leave the page, or a touch screen stops reporting the finger.
  function dropOnto(over) {
    const { node, list } = drag;
    const from = Number(node.dataset.index);
    move(content[list], from, Number(over.dataset.index));
    const forward = node.compareDocumentPosition(over) & Node.DOCUMENT_POSITION_FOLLOWING;
    let neighbour;
    do {
      neighbour = forward ? node.nextElementSibling : node.previousElementSibling;
      node.parentNode.insertBefore(neighbour, forward ? node : node.nextSibling);
    } while (neighbour !== over);

    // Renumber to match the lists again (the dock shows only some contacts).
    const shown = content[list].map((item, i) => [item, i])
      .filter(([item]) => list === "sections" || (item.web && item.url));
    home.querySelectorAll(`.slot[data-list="${list}"]`)
      .forEach((slotNode, i) => { slotNode.dataset.index = shown[i][1]; });
    changed();
  }

  function endDrag() {
    if (!drag) return;
    clearTimeout(drag.timer);
    const wasActive = drag.active;
    if (drag.ghost) drag.ghost.remove();
    drag = null;
    if (wasActive) {
      // The click that follows a drag must not open the app.
      const swallow = (event) => { event.stopPropagation(); event.preventDefault(); };
      window.addEventListener("click", swallow, { capture: true, once: true });
      setTimeout(() => window.removeEventListener("click", swallow, { capture: true }), 50);
      drawHome();
    }
  }

  home.addEventListener("pointerdown", (event) => {
    const node = event.target.closest(".slot[data-list]");
    if (!node || event.button !== 0 || event.target.closest(".badge")) return;
    drag = { node, list: node.dataset.list, x: event.clientX, y: event.clientY,
      mouse: event.pointerType === "mouse", active: false };
    // On touch, press and hold first, like a real phone; otherwise swiping scrolls.
    if (!drag.mouse) drag.timer = setTimeout(startDrag, 450);
  });
  window.addEventListener("pointermove", (event) => {
    if (!drag) return;
    if (!drag.active) {
      const far = Math.hypot(event.clientX - drag.x, event.clientY - drag.y) > 8;
      if (far && drag.mouse) startDrag();
      else if (far) endDrag();
      return;
    }
    placeGhost(event.clientX, event.clientY);
    const under = document.elementFromPoint(event.clientX, event.clientY);
    const over = under && under.closest(`.slot[data-list="${drag.list}"]`);
    if (over && over !== drag.node) dropOnto(over);
  });
  window.addEventListener("pointerup", endDrag);
  window.addEventListener("pointercancel", endDrag);
  window.addEventListener("touchmove", (event) => { if (drag && drag.active) event.preventDefault(); }, { passive: false });
  home.addEventListener("contextmenu", (event) => { if (event.target.closest(".slot")) event.preventDefault(); });

  // ---- saving ---------------------------------------------------------------------

  async function save() {
    const editsAtStart = edits;
    saveButton.disabled = true;
    setStatus("Saving…");
    let response;
    try {
      response = await fetch(saveButton.dataset.url, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify({ version, content }),
      });
    } catch {
      saveButton.disabled = false;
      setStatus("Not saved. The server could not be reached.", true);
      return;
    }
    const result = await response.json().catch(() => ({}));
    if (response.ok) {
      version = result.version;
      // Anything typed while saving is still unsaved.
      setDirty(edits !== editsAtStart);
      setStatus(dirty ? "Unsaved changes" : "Saved. The website is updated.");
      return;
    }
    saveButton.disabled = false;
    if (response.status === 401) {
      setStatus("Not saved: your session ended. ", true);
      // A new tab keeps what you typed.
      statusLine.append(el("a", { href: saveButton.dataset.login, target: "_blank", textContent: "Sign in again" }),
        ", copy your text, then reload this page.");
    } else {
      setStatus(`Not saved. ${result.error || "Try again."}`, true);
    }
  }

  saveButton.addEventListener("click", save);
  discardButton.addEventListener("click", () => { setDirty(false); location.reload(); });
  document.getElementById("download").addEventListener("click", (event) => {
    if (dirty) {
      event.preventDefault();
      setStatus("Save your changes first. The PDF is made from the saved version.", true);
    }
  });
  window.addEventListener("beforeunload", (event) => { if (dirty) event.preventDefault(); });
  window.addEventListener("hashchange", sync);
  window.addEventListener("popstate", sync);
  homebar.addEventListener("click", (event) => { event.preventDefault(); closeSheet(); goHome(); });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    if (backdrop) closeSheet();
    else if (openIndex !== null) goHome();
    else if (arranging) setArranging(false);
  });
  // Fields are measured again once the web fonts have arrived.
  document.fonts.ready.then(() => screen.querySelectorAll("textarea").forEach(grow));

  drawHome();
  sync();
})();
