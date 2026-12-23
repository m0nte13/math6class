// Общие скрипты: мобильное меню, формулы KaTeX, подтверждения, фильтры.
(function () {
  "use strict";

  // Рендер LaTeX во всём документе (или внутри переданного элемента)
  window.renderMath = function (root) {
    if (typeof window.renderMathInElement !== "function") return;
    window.renderMathInElement(root || document.body, {
      delimiters: [
        { left: "$$", right: "$$", display: true },
        { left: "\\[", right: "\\]", display: true },
        { left: "$", right: "$", display: false },
        { left: "\\(", right: "\\)", display: false }
      ],
      ignoredTags: ["script", "noscript", "style", "textarea", "pre", "code", "input", "select", "option"],
      throwOnError: false
    });
  };

  // Окно подтверждения на странице. Системный confirm() не используем:
  // во встроенных браузерах (мессенджеры, панели приложений) он бывает
  // заблокирован и сразу возвращает «Отмена».
  window.showConfirm = function (message, okLabel) {
    return new Promise(function (resolve) {
      var overlay = document.createElement("div");
      overlay.className = "modal-overlay";
      overlay.innerHTML =
        '<div class="modal glass glass-strong" role="dialog" aria-modal="true">' +
        '<p class="modal-text"></p>' +
        '<div class="modal-actions">' +
        '<button type="button" class="btn btn-ghost" data-answer="no">Отмена</button>' +
        '<button type="button" class="btn btn-glow" data-answer="yes"></button>' +
        "</div></div>";
      overlay.querySelector(".modal-text").textContent = message;
      overlay.querySelector('[data-answer="yes"]').textContent = okLabel || "Да";
      var previousFocus = document.activeElement;

      function close(answer) {
        document.removeEventListener("keydown", onKey);
        overlay.remove();
        if (previousFocus && previousFocus.focus) previousFocus.focus();
        resolve(answer);
      }
      function onKey(e) {
        if (e.key === "Escape") close(false);
      }
      overlay.addEventListener("click", function (e) {
        var btn = e.target.closest("[data-answer]");
        if (btn) close(btn.dataset.answer === "yes");
        else if (e.target === overlay) close(false);
      });
      document.addEventListener("keydown", onKey);
      document.body.appendChild(overlay);
      overlay.querySelector('[data-answer="yes"]').focus();
    });
  };

  document.addEventListener("DOMContentLoaded", function () {
    window.renderMath();

    // Мобильное меню
    var burger = document.querySelector(".burger");
    var menu = document.getElementById("nav-menu");
    if (burger && menu) {
      burger.addEventListener("click", function () {
        var open = menu.classList.toggle("open");
        burger.setAttribute("aria-expanded", open ? "true" : "false");
        burger.setAttribute("aria-label", open ? "Закрыть меню" : "Открыть меню");
      });
      menu.querySelectorAll("a").forEach(function (link) {
        link.addEventListener("click", function () {
          menu.classList.remove("open");
          burger.setAttribute("aria-expanded", "false");
        });
      });
    }

    // Закрытие флеш-сообщений
    document.querySelectorAll(".flash-close").forEach(function (btn) {
      btn.addEventListener("click", function () { btn.closest(".flash").remove(); });
    });

    // Подтверждение опасных действий
    document.querySelectorAll("form[data-confirm]").forEach(function (form) {
      form.addEventListener("submit", function (event) {
        event.preventDefault();
        window.showConfirm(form.dataset.confirm).then(function (ok) {
          if (ok) form.submit();  // submit() не вызывает событие повторно
        });
      });
    });

    // Быстрый фильтр списков (например, состав группы)
    document.querySelectorAll("[data-filter-target]").forEach(function (input) {
      var list = document.querySelector(input.dataset.filterTarget);
      if (!list) return;
      input.addEventListener("input", function () {
        var q = input.value.trim().toLowerCase();
        list.querySelectorAll("[data-search]").forEach(function (item) {
          item.style.display = item.dataset.search.indexOf(q) === -1 ? "none" : "";
        });
      });
    });
  });
})();
