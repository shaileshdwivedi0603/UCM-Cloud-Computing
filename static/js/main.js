// Site interactions. Plain JavaScript, no libraries; every feature checks that its
// elements exist, so this one file works on every page.
(function () {
  "use strict";
  var root = document.documentElement;
  var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ------------------------------------------------------------ theme toggle
  function toggleTheme() {
    var next = root.getAttribute("data-theme") === "light" ? "dark" : "light";
    root.setAttribute("data-theme", next);
    try { localStorage.setItem("theme", next); } catch (e) { /* storage blocked */ }
  }
  document.querySelectorAll("[data-theme-toggle]").forEach(function (btn) {
    btn.addEventListener("click", toggleTheme);
  });

  // ------------------------------------------------------------ mobile menu
  var menuBtn = document.querySelector("[data-menu-toggle]");
  var navLinks = document.getElementById("nav-links");
  if (menuBtn && navLinks) {
    menuBtn.addEventListener("click", function () {
      var open = navLinks.classList.toggle("is-open");
      menuBtn.setAttribute("aria-expanded", String(open));
      menuBtn.setAttribute("aria-label", open ? "Close menu" : "Open menu");
    });
  }

  // ------------------------------------------------------------ reveal on scroll
  var revealEls = document.querySelectorAll(".reveal");
  if (reduceMotion || !("IntersectionObserver" in window)) {
    revealEls.forEach(function (el) { el.classList.add("is-visible"); });
  } else {
    var revealer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add("is-visible");
          revealer.unobserve(entry.target);
        }
      });
    }, { rootMargin: "0px 0px -8% 0px", threshold: 0.08 });
    revealEls.forEach(function (el) { revealer.observe(el); });
  }

  // ------------------------------------------------------------ animated counters
  // The real number is already in the HTML (works without JS and for search
  // engines); this just counts up to it the first time it scrolls into view.
  var counters = document.querySelectorAll("[data-count-to]");
  if (!reduceMotion && "IntersectionObserver" in window) {
    var counterObs = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        var el = entry.target;
        var target = parseInt(el.getAttribute("data-count-to"), 10);
        counterObs.unobserve(el);
        if (isNaN(target)) return;
        var start = null, duration = 1100;
        function step(ts) {
          if (start === null) start = ts;
          var p = Math.min((ts - start) / duration, 1);
          el.textContent = String(Math.round(target * (1 - Math.pow(1 - p, 3))));  // ease-out
          if (p < 1) requestAnimationFrame(step);
        }
        requestAnimationFrame(step);
      });
    }, { threshold: 0.6 });
    counters.forEach(function (el) { counterObs.observe(el); });
  }

  // ------------------------------------------------------------ project filter
  var filterBar = document.querySelector("[data-filter-bar]");
  if (filterBar) {
    var cards = document.querySelectorAll(".project[data-tags]");
    var status = document.querySelector("[data-filter-status]");
    filterBar.addEventListener("click", function (e) {
      var chip = e.target.closest("[data-filter]");
      if (!chip) return;
      var tag = chip.getAttribute("data-filter");
      filterBar.querySelectorAll("[data-filter]").forEach(function (c) {
        var active = c === chip;
        c.classList.toggle("is-active", active);
        c.setAttribute("aria-pressed", String(active));
      });
      var shown = 0;
      cards.forEach(function (card) {
        var match = tag === "*" || card.getAttribute("data-tags").split("|").indexOf(tag) !== -1;
        card.classList.toggle("is-hidden", !match);
        if (match) { shown++; card.classList.add("is-visible"); }
      });
      if (status) {
        status.textContent = tag === "*" ? "Showing all " + shown + " projects"
          : "Showing " + shown + " project" + (shown === 1 ? "" : "s") + " tagged “" + tag + "”";
      }
    });
  }

  // ------------------------------------------------------------ print resume
  document.querySelectorAll("[data-print]").forEach(function (btn) {
    btn.addEventListener("click", function () { window.print(); });
  });
  if (location.pathname.indexOf("/resume") === 0 && location.hash === "#print") {
    history.replaceState(null, "", location.pathname);
    setTimeout(function () { window.print(); }, 400);
  }

  // ------------------------------------------------------------ contact form
  var form = document.querySelector("[data-contact-form]");
  if (form) {
    var formStatus = form.querySelector("[data-form-status]");
    var submitBtn = form.querySelector("button[type=submit]");
    function setStatus(msg, ok) {
      formStatus.textContent = msg;
      formStatus.className = "form-status " + (ok ? "is-ok" : "is-err");
    }
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      // Built-in browser validation, with the fields marked for screen readers
      var firstInvalid = null;
      form.querySelectorAll("input[required], textarea[required]").forEach(function (f) {
        var bad = !f.checkValidity();
        f.setAttribute("aria-invalid", String(bad));
        if (bad && !firstInvalid) firstInvalid = f;
      });
      if (firstInvalid) {
        setStatus("Please fill in your name, a valid email and a message (at least 10 characters).", false);
        firstInvalid.focus();
        return;
      }
      var payload = {
        name: form.elements.name.value.trim(),
        email: form.elements.email.value.trim(),
        message: form.elements.message.value.trim(),
        website: form.elements.website.value  // honeypot
      };
      submitBtn.disabled = true;
      setStatus("Sending…", true);
      fetch(form.getAttribute("data-endpoint"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      }).then(function (res) {
        return res.json().catch(function () { return {}; }).then(function (body) {
          if (!res.ok) throw new Error(body.error || "Something went wrong (" + res.status + ").");
          form.reset();
          setStatus("Thanks! Your message has been sent - I'll get back to you soon.", true);
        });
      }).catch(function (err) {
        setStatus(err.message + " You can also reach me on LinkedIn.", false);
      }).finally(function () {
        submitBtn.disabled = false;
      });
    });
  }

  // ------------------------------------------------------------ command palette (Ctrl/Cmd + K)
  var dialog = document.getElementById("palette");
  var dataEl = document.getElementById("palette-data");
  if (dialog && dataEl && typeof dialog.showModal === "function") {
    var items = JSON.parse(dataEl.textContent);
    var input = document.getElementById("palette-input");
    var list = document.getElementById("palette-list");
    var filtered = items, selected = 0;

    function render() {
      list.innerHTML = "";
      if (!filtered.length) {
        var empty = document.createElement("li");
        empty.className = "empty";
        empty.textContent = "No matches";
        list.appendChild(empty);
        return;
      }
      filtered.forEach(function (item, i) {
        var li = document.createElement("li");
        li.id = "palette-opt-" + i;
        li.setAttribute("role", "option");
        li.setAttribute("aria-selected", String(i === selected));
        var label = document.createElement("span");
        label.textContent = item.label;
        var hint = document.createElement("span");
        hint.className = "hint";
        hint.textContent = item.hint;
        li.appendChild(label);
        li.appendChild(hint);
        li.addEventListener("mousemove", function () { if (selected !== i) { selected = i; render(); } });
        li.addEventListener("click", function () { run(item); });
        list.appendChild(li);
      });
      input.setAttribute("aria-activedescendant", "palette-opt-" + selected);
      var sel = document.getElementById("palette-opt-" + selected);
      if (sel) sel.scrollIntoView({ block: "nearest" });
    }

    function filter() {
      var q = input.value.trim().toLowerCase();
      // Match every word typed, in any order ("ai proj" finds "Applied AI projects")
      var words = q.split(/\s+/).filter(Boolean);
      filtered = items.filter(function (item) {
        var text = (item.label + " " + item.hint).toLowerCase();
        return words.every(function (w) { return text.indexOf(w) !== -1; });
      });
      selected = 0;
      render();
    }

    function open() {
      input.value = "";
      filter();
      dialog.showModal();
      input.focus();
    }

    function run(item) {
      dialog.close();
      if (item.action === "theme") { toggleTheme(); return; }
      if (/^https?:/.test(item.url)) { window.open(item.url, "_blank", "noopener"); return; }
      location.href = item.url;
    }

    document.querySelectorAll("[data-palette-open]").forEach(function (b) { b.addEventListener("click", open); });
    document.addEventListener("keydown", function (e) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        dialog.open ? dialog.close() : open();
      } else if (e.key === "/" && !dialog.open && !/input|textarea/i.test(document.activeElement.tagName)) {
        e.preventDefault();
        open();
      }
    });
    input.addEventListener("input", filter);
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") { e.preventDefault(); selected = Math.min(selected + 1, filtered.length - 1); render(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); selected = Math.max(selected - 1, 0); render(); }
      else if (e.key === "Enter" && filtered[selected]) { e.preventDefault(); run(filtered[selected]); }
    });
    // Clicking the dimmed backdrop closes the palette
    dialog.addEventListener("click", function (e) { if (e.target === dialog) dialog.close(); });
  }
})();
