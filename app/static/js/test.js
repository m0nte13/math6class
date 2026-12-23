// Прохождение теста: таймер, автосохранение, учёт ухода со вкладки.
// Важно: таймер здесь только показывает время. Реальный срок хранит сервер,
// и ответы после него не принимаются.
(function () {
  "use strict";

  var root = document.getElementById("test-root");
  if (!root) return;

  var form = document.getElementById("test-form");
  var statusEl = document.getElementById("save-status");
  var timerEl = document.getElementById("timer");
  var answeredEl = document.getElementById("answered-count");
  var csrf = document.querySelector('meta[name="csrf-token"]').content;
  var saveUrl = root.dataset.saveUrl;
  var eventUrl = root.dataset.eventUrl;

  var dirty = false;
  var submitting = false;
  var saving = false;
  var debounceId = null;

  // ---------- Сбор ответов ----------
  function collect() {
    var answers = {};
    form.querySelectorAll("[data-qid]").forEach(function (block) {
      var qid = block.dataset.qid;
      var type = block.dataset.type;
      if (type === "single") {
        var checked = block.querySelector("input:checked");
        answers[qid] = checked ? checked.value : null;
      } else if (type === "multiple") {
        answers[qid] = Array.prototype.map.call(block.querySelectorAll("input:checked"), function (i) { return i.value; });
      } else {
        var input = block.querySelector("input[type=text]");
        answers[qid] = input ? input.value : "";
      }
    });
    return answers;
  }

  function isAnswered(block) {
    var type = block.dataset.type;
    if (type === "single" || type === "multiple") return !!block.querySelector("input:checked");
    var input = block.querySelector("input[type=text]");
    return !!(input && input.value.trim());
  }

  function updateProgress() {
    var count = 0;
    form.querySelectorAll("[data-qid]").forEach(function (block) {
      var done = isAnswered(block);
      if (done) count++;
      var dot = document.querySelector('[data-dot="' + block.dataset.qid + '"]');
      if (dot) dot.classList.toggle("done", done);
    });
    if (answeredEl) answeredEl.textContent = count;
    return count;
  }

  function setStatus(text) {
    if (statusEl) statusEl.textContent = text;
  }

  // ---------- Автосохранение ----------
  function save() {
    if (submitting || saving || !dirty) return Promise.resolve();
    saving = true;
    dirty = false;
    setStatus("Сохранение…");
    return fetch(saveUrl, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
      body: JSON.stringify({ answers: collect() })
    })
      .then(function (r) { return r.json().catch(function () { return { ok: false, error: "Ошибка сервера" }; }); })
      .then(function (data) {
        if (data.ok) {
          var now = new Date();
          setStatus("Сохранено в " + now.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit", second: "2-digit" }));
          if (data.remaining !== null && data.remaining !== undefined) syncTimer(data.remaining);
        } else {
          setStatus(data.error || "Не удалось сохранить");
          if (data.finished && data.redirect) {
            submitting = true;
            window.location.href = data.redirect;
          } else {
            dirty = true;  // повторим при следующем периодическом сохранении
          }
        }
      })
      .catch(function () {
        dirty = true;
        setStatus("Нет связи — повторим сохранение");
      })
      .finally(function () { saving = false; });
  }

  function scheduleSave(delay) {
    dirty = true;
    clearTimeout(debounceId);
    debounceId = setTimeout(save, delay);
  }

  form.addEventListener("change", function () { updateProgress(); scheduleSave(400); });
  form.addEventListener("input", function (e) {
    if (e.target.type === "text") { updateProgress(); scheduleSave(1500); }
  });
  // Запасное периодическое сохранение (например, после обрыва связи)
  setInterval(function () { if (dirty) save(); }, 15000);

  // ---------- Таймер ----------
  var remainingAtSync = root.dataset.remaining === "" ? null : parseInt(root.dataset.remaining, 10);
  var syncedAt = performance.now();

  function syncTimer(serverRemaining) {
    remainingAtSync = serverRemaining;
    syncedAt = performance.now();
  }

  function pad(n) { return n < 10 ? "0" + n : String(n); }

  function tick() {
    if (remainingAtSync === null || !timerEl) return;
    var left = Math.max(0, Math.round(remainingAtSync - (performance.now() - syncedAt) / 1000));
    var h = Math.floor(left / 3600);
    var m = Math.floor((left % 3600) / 60);
    var s = left % 60;
    timerEl.textContent = (h ? h + ":" + pad(m) : pad(m)) + ":" + pad(s);
    timerEl.classList.toggle("warn", left <= 60);
    if (left <= 0) autoSubmit();
  }

  function autoSubmit() {
    if (submitting) return;
    submitting = true;
    setStatus("Время вышло — отправляем ответы…");
    form.querySelector('[name="auto"]').value = "1";
    form.submit();
  }

  if (remainingAtSync !== null) {
    tick();
    setInterval(tick, 250);
  }

  // ---------- Ручная сдача ----------
  form.addEventListener("submit", function (event) {
    event.preventDefault();
    if (submitting) return;
    var total = form.querySelectorAll("[data-qid]").length;
    var answered = updateProgress();
    var message = answered < total
      ? "Вы ответили на " + answered + " из " + total + " вопросов. Сдать тест?"
      : "Сдать тест? Изменить ответы будет нельзя.";
    window.showConfirm(message, "Сдать тест").then(function (ok) {
      if (!ok || submitting) return;
      submitting = true;
      clearTimeout(debounceId);
      setStatus("Отправляем ответы…");
      form.submit();
    });
  });

  // ---------- Копирование заданий ----------
  document.addEventListener("copy", function (event) {
    if (event.target instanceof Element && event.target.matches("input, textarea")) return;
    var selection = window.getSelection();
    if (!selection || selection.isCollapsed) return;
    for (var index = 0; index < selection.rangeCount; index++) {
      var range = selection.getRangeAt(index);
      if (range.intersectsNode(form)) {
        event.preventDefault();
        return;
      }
    }
  });

  form.addEventListener("dragstart", function (event) {
    if (!event.target.matches("input, textarea")) event.preventDefault();
  });

  // ---------- Уход со вкладки ----------
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState !== "hidden" || submitting) return;
    fetch(eventUrl, {
      method: "POST",
      credentials: "same-origin",
      keepalive: true,
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
      body: JSON.stringify({ type: "hidden" })
    }).catch(function () {});
    if (dirty) save();
  });

  window.addEventListener("beforeunload", function (event) {
    if (dirty && !submitting) {
      event.preventDefault();
      event.returnValue = "";
    }
  });

  updateProgress();
})();
