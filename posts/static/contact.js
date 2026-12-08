async function solveContactChallenge(challenge) {
  const encoder = new TextEncoder();
  const batchSize = 32;

  for (let start = 0; start < 2 ** 20; start += batchSize) {
    const candidates = Array.from({ length: batchSize }, (_, offset) =>
      (start + offset).toString(16).padStart(8, "0"),
    );
    const matches = await Promise.all(
      candidates.map(async (proof) => {
        const digest = new Uint8Array(
          await crypto.subtle.digest(
            "SHA-256",
            encoder.encode(`${challenge}:${proof}`),
          ),
        );
        return digest[0] === 0 && digest[1] === 0;
      }),
    );
    const match = matches.indexOf(true);
    if (match !== -1) return candidates[match];
  }
  throw new Error("No contact proof found");
}

const form = document.getElementById("contact-form");
const submit = form.querySelector('input[type="submit"]');
const statusMessage = document.getElementById("contact-status");
const errorMessage = document.getElementById("contact-error");
const proof = form.elements.namedItem("proof");

if (globalThis.crypto?.subtle) {
  submit.disabled = false;
  form.addEventListener("submit", async (event) => {
    if (proof.value) return;
    event.preventDefault();
    if (submit.disabled) return;

    submit.disabled = true;
    errorMessage.hidden = true;
    statusMessage.hidden = false;
    try {
      proof.value = await solveContactChallenge(
        form.elements.namedItem("challenge").value,
      );
    } catch {
      errorMessage.hidden = false;
    } finally {
      statusMessage.hidden = true;
      submit.disabled = false;
    }
    if (proof.value) {
      // Start a new submission after the original submit event has finished.
      setTimeout(() => form.requestSubmit(submit), 0);
    }
  });
} else {
  errorMessage.hidden = false;
}
