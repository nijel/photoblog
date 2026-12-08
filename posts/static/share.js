const sharing = document.getElementById("entry-sharing");
const shareButton = document.getElementById("share-entry");
const copyButton = document.getElementById("copy-entry-link");
const shareStatus = document.getElementById("share-status");
const manualCopy = document.getElementById("share-manual");
const shareInput = document.getElementById("share-url");
const entryUrl = new URL(sharing.dataset.url, window.location.origin).href;

function showLinkForManualCopy() {
  manualCopy.hidden = false;
  shareInput.focus();
  shareInput.select();
  shareStatus.textContent = "Odkaz můžete zkopírovat ručně.";
}

shareInput.value = entryUrl;
sharing.hidden = false;

copyButton.addEventListener("click", async () => {
  shareStatus.textContent = "";
  manualCopy.hidden = true;
  try {
    await navigator.clipboard.writeText(entryUrl);
    shareStatus.textContent = "Odkaz byl zkopírován.";
  } catch {
    showLinkForManualCopy();
  }
});

if (typeof navigator.share === "function") {
  shareButton.hidden = false;
  shareButton.addEventListener("click", async () => {
    shareStatus.textContent = "";
    manualCopy.hidden = true;
    try {
      await navigator.share({
        title: document.getElementById("entry-title").textContent,
        url: entryUrl,
      });
    } catch (error) {
      if (error.name !== "AbortError") {
        showLinkForManualCopy();
      }
    }
  });
}
