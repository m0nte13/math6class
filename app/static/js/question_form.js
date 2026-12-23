// Конструктор вопроса: показ полей по типу, варианты ответа, предпросмотр LaTeX.
(function () {
  "use strict";

  var form = document.getElementById("question-form");
  if (!form) return;

  var typeSelect = form.querySelector('[name="type"]');
  var optionsBox = document.getElementById("options");
  var template = document.getElementById("option-template");
  var textArea = form.querySelector('[name="text"]');
  var preview = document.getElementById("text-preview");

  // Показываем только поля выбранного типа вопроса
  function updateSections() {
    var type = typeSelect.value;
    form.querySelectorAll(".type-section").forEach(function (section) {
      section.hidden = section.dataset.types.split(" ").indexOf(type) === -1;
    });
  }

  // Для «одного варианта» галочка ведёт себя как переключатель
  optionsBox.addEventListener("change", function (e) {
    if (e.target.name !== "option_correct" || typeSelect.value !== "single" || !e.target.checked) return;
    optionsBox.querySelectorAll('[name="option_correct"]').forEach(function (box) {
      if (box !== e.target) box.checked = false;
    });
  });

  optionsBox.addEventListener("click", function (e) {
    var btn = e.target.closest(".remove-option");
    if (!btn) return;
    var rows = optionsBox.querySelectorAll(".option-row");
    if (rows.length > 2) {
      btn.closest(".option-row").remove();
    } else {
      btn.closest(".option-row").querySelector('[name="option_text"]').value = "";
    }
  });

  document.getElementById("add-option").addEventListener("click", function () {
    var row = template.content.firstElementChild.cloneNode(true);
    optionsBox.appendChild(row);
    row.querySelector('[name="option_text"]').focus();
  });

  // Перед отправкой перенумеровываем галочки, чтобы индексы совпадали со строками
  form.addEventListener("submit", function () {
    optionsBox.querySelectorAll(".option-row").forEach(function (row, index) {
      row.querySelector('[name="option_correct"]').value = String(index);
    });
  });

  // Живой предпросмотр формул
  var previewTimer = null;
  function updatePreview() {
    preview.textContent = textArea.value || "Здесь появится вопрос с формулами";
    if (window.renderMath) window.renderMath(preview);
  }
  textArea.addEventListener("input", function () {
    clearTimeout(previewTimer);
    previewTimer = setTimeout(updatePreview, 250);
  });

  typeSelect.addEventListener("change", updateSections);
  updateSections();
  window.addEventListener("load", updatePreview);
})();
