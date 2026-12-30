// Scan page: preview the chosen photo and show a busy state while the server runs OCR.
(function () {
  const input = document.getElementById("receipt-input");
  const preview = document.getElementById("preview");
  const text = document.getElementById("drop-text");
  const form = document.getElementById("scan-form");
  const button = document.getElementById("scan-button");
  const MAX = 8 * 1024 * 1024;

  input.addEventListener("change", () => {
    const file = input.files[0];
    if (!file) return;
    if (file.size > MAX) {
      alert("That photo is larger than 8 MB. Please choose a smaller one.");
      input.value = "";
      return;
    }
    preview.src = URL.createObjectURL(file);
    preview.hidden = false;
    text.hidden = true;
  });

  form.addEventListener("submit", () => {
    button.disabled = true;
    button.textContent = "Reading receipt…";
  });
})();
