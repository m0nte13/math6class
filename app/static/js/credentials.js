// Страница созданных учеников: печать и копирование списка «никнейм — класс — пароль».
// Вынесено в отдельный файл: политика безопасности (CSP) запрещает встроенные скрипты.
(function () {
  "use strict";

  var printBtn = document.getElementById("print-credentials");
  if (printBtn) printBtn.addEventListener("click", function () { window.print(); });

  var copyBtn = document.getElementById("copy-credentials");
  if (!copyBtn) return;
  copyBtn.addEventListener("click", function () {
    var rows = Array.prototype.map.call(document.querySelectorAll(".credentials tbody tr"), function (tr) {
      return Array.prototype.map.call(tr.cells, function (td) { return td.innerText.trim(); }).join("\t");
    });
    navigator.clipboard.writeText(rows.join("\n")).then(function () {
      copyBtn.textContent = "Скопировано";
    }, function () {
      copyBtn.textContent = "Не удалось скопировать";
    });
  });
})();
