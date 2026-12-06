"use strict";
(() => {
  const root = document.documentElement;
  let preference = null;
  try {
    preference = localStorage.getItem("bridge-colour-theme");
  } catch (_) {
    /* Storage is optional. */
  }
  if (preference === "light" || preference === "dark")
    root.dataset.theme = preference;
  const theme = document.querySelector(".theme-toggle");
  const darkMode = () =>
    root.dataset.theme === "dark" ||
    (root.dataset.theme !== "light" &&
      window.matchMedia("(prefers-color-scheme: dark)").matches);
  const updateThemeLabel = () => {
    if (theme)
      theme.setAttribute(
        "aria-label",
        `Switch to ${darkMode() ? "light" : "dark"} theme`,
      );
  };
  updateThemeLabel();
  theme?.addEventListener("click", () => {
    root.dataset.theme = darkMode() ? "light" : "dark";
    try {
      localStorage.setItem("bridge-colour-theme", root.dataset.theme);
    } catch (_) {
      /* Still works without persistence. */
    }
    updateThemeLabel();
  });
  const menu = document.querySelector(".menu-toggle");
  const nav = document.getElementById(
    menu?.getAttribute("aria-controls") || "primary-nav",
  );
  const closeMenu = () => {
    menu?.setAttribute("aria-expanded", "false");
    nav?.classList.remove("is-open");
  };
  menu?.addEventListener("click", () => {
    const open = menu.getAttribute("aria-expanded") !== "true";
    menu.setAttribute("aria-expanded", String(open));
    nav?.classList.toggle("is-open", open);
  });
  document.addEventListener("keydown", (event) => {
    if (
      event.key === "Escape" &&
      menu?.getAttribute("aria-expanded") === "true"
    ) {
      closeMenu();
      menu.focus();
    }
  });
  nav
    ?.querySelectorAll("a")
    .forEach((link) => link.addEventListener("click", closeMenu));
  const welcomeBand = document.querySelector(".welcome-band");
  const welcomeOriginal = document.querySelector(".welcome-original");
  const welcomeTrack = document.querySelector(".welcome-track");
  const welcomeWindow = document.querySelector(".welcome-window");
  const welcomeHelp = document.querySelector(".welcome-motion-help");
  const welcomePause = document.querySelector(".welcome-pause");
  const welcomeStillNote = document.querySelector(".welcome-still-note");
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  if (welcomeBand && welcomeOriginal && welcomeTrack && welcomeWindow) {
    let userPaused = false;
    let hoverPaused = false;
    let lastSize = "";
    try {
      userPaused = sessionStorage.getItem("bridge-welcomes-paused") === "true";
    } catch (_) {
      /* The pause control still works when optional storage is unavailable. */
    }
    const stillMode = () => reducedMotion.matches;
    const sizeLoop = () => {
      if (stillMode()) {
        welcomeTrack.querySelectorAll("[data-welcome-copy]").forEach((copy) => copy.remove());
        lastSize = "";
        return;
      }
      const distance = welcomeOriginal.getBoundingClientRect().width;
      const available = welcomeWindow.getBoundingClientRect().width;
      if (!distance || !available) return;
      const size = `${distance}:${available}`;
      if (size === lastSize) return;
      lastSize = size;
      welcomeTrack.querySelectorAll("[data-welcome-copy]").forEach((copy) => copy.remove());
      // Enough decorative copies to cover the window at every point in the loop.
      for (let i = 0; i < Math.ceil(available / distance); i++) {
        const copy = welcomeOriginal.cloneNode(true);
        copy.classList.remove("welcome-original");
        copy.classList.add("welcome-copy");
        copy.dataset.welcomeCopy = "";
        copy.setAttribute("aria-hidden", "true");
        copy.setAttribute("inert", "");
        copy.removeAttribute("aria-label");
        welcomeTrack.append(copy);
      }
      welcomeTrack.style.setProperty("--welcome-distance", `${distance}px`);
      welcomeTrack.style.setProperty("--welcome-duration", `${Math.max(12, distance / 32)}s`);
    };
    const updateWelcomes = () => {
      const still = stillMode();
      const paused = userPaused || hoverPaused || still;
      welcomeBand.dataset.reducedMotion = String(reducedMotion.matches);
      welcomeBand.dataset.paused = String(paused);
      welcomeTrack.style.setProperty("--welcome-play-state", paused ? "paused" : "running");
      welcomeBand.setAttribute("aria-label", `Welcome in the languages of our communities${paused ? "; scrolling paused" : ""}`);
      if (welcomePause) {
        welcomePause.hidden = still;
        // The label describes the persistent choice, not a temporary hover pause.
        welcomePause.textContent = userPaused ? "Resume welcomes" : "Pause welcomes";
      }
      if (welcomeStillNote) welcomeStillNote.hidden = !still;
      if (welcomeHelp) {
        welcomeHelp.hidden = still;
      }
      welcomeBand.tabIndex = still ? -1 : 0;
      welcomeBand.setAttribute("aria-describedby", still ? "welcome-still-note" : "welcome-motion-help");
      sizeLoop();
    };
    const toggleWelcomePause = () => {
      if (stillMode()) return;
      userPaused = !userPaused;
      try {
        if (userPaused) sessionStorage.setItem("bridge-welcomes-paused", "true");
        else sessionStorage.removeItem("bridge-welcomes-paused");
      } catch (_) {
        /* Animation controls never depend on storage. */
      }
      updateWelcomes();
    };
    welcomePause?.addEventListener("click", toggleWelcomePause);
    welcomeBand.addEventListener("keydown", (event) => {
      if (event.code !== "Space" || event.target !== welcomeBand || event.repeat || stillMode()) return;
      event.preventDefault();
      toggleWelcomePause();
    });
    welcomeBand.addEventListener("mouseenter", () => {
      if (!window.matchMedia("(hover: hover)").matches) return;
      hoverPaused = true;
      updateWelcomes();
    });
    welcomeBand.addEventListener("mouseleave", () => {
      hoverPaused = false;
      updateWelcomes();
    });
    reducedMotion.addEventListener("change", updateWelcomes);
    const startWelcomes = () => {
      welcomeBand.classList.add("is-ready");
      welcomeBand.tabIndex = 0;
      welcomeBand.setAttribute("aria-describedby", "welcome-motion-help");
      if (welcomeHelp) welcomeHelp.hidden = false;
      updateWelcomes();
      if (typeof ResizeObserver !== "undefined") {
        const observer = new ResizeObserver(sizeLoop);
        observer.observe(welcomeWindow);
        observer.observe(welcomeOriginal);
      } else {
        window.addEventListener("resize", sizeLoop);
      }
    };
    if (document.fonts?.ready) document.fonts.ready.then(startWelcomes);
    else startWelcomes();
  }
  const cards = [...document.querySelectorAll("[data-category-tags]")];
  const filters = [...document.querySelectorAll("[data-award-filter]")];
  filters.forEach((button) =>
    button.addEventListener("click", () => {
      const filter = button.dataset.awardFilter;
      filters.forEach((item) =>
        item.setAttribute("aria-pressed", String(item === button)),
      );
      let visible = 0;
      cards.forEach((card) => {
        card.hidden =
          filter !== "all" &&
          !card.dataset.categoryTags.split(",").includes(filter);
        if (!card.hidden) visible++;
      });
      const count = document.getElementById("category-count");
      if (count)
        count.textContent = `${visible} of ${cards.length} award categories`;
      const empty = document.getElementById("category-empty");
      if (empty) empty.hidden = visible !== 0;
    }),
  );
  document
    .querySelectorAll("textarea[data-word-limit]")
    .forEach((field, index) => {
      const counter = document.createElement("span");
      counter.className = "word-counter";
      counter.id = `${field.id || "answer-" + index}-word-count`;
      field.setAttribute(
        "aria-describedby",
        `${field.getAttribute("aria-describedby") || ""} ${counter.id}`.trim(),
      );
      field.insertAdjacentElement("afterend", counter);
      const refresh = () => {
        const count = field.value.trim()
          ? field.value.trim().split(/\s+/u).length
          : 0;
        const limit = Number(field.dataset.wordLimit);
        counter.textContent = `${count} / ${limit} words`;
        counter.classList.toggle("over", count > limit);
        field.setCustomValidity(count > limit ? `Please use no more than ${limit} words.` : "");
      };
      field.form?.addEventListener("submit", (event) => {
        refresh();
        if (field.validity.customError) {
          event.preventDefault();
          field.reportValidity();
        }
      });
      field.addEventListener("input", refresh);
      refresh();
    });
})();
