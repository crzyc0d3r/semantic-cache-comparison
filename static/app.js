"use strict";
const form = document.getElementById("compare-form");
const status = document.getElementById("status");
const submit = form.querySelector('button[type="submit"]');
const element = (tag, text, className) => {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
};
function render(target, data) {
  target.replaceChildren();
  const latency = element("p", data.latency_ms.toFixed(2) + " ms", "latency");
  target.append(latency, element("p", data.source === "cache" ? "Cache hit · no model call" : "Generated · one model call", "source"));
  const values = document.createElement("dl");
  [["Input usage", data.input_tokens], ["Output usage", data.output_tokens]].forEach(([label, value]) => {
    values.append(element("dt", label), element("dd", value === null ? "Not reported" : String(value)));
  });
  target.append(values, element("p", data.usage_source, "usage-note"), element("p", data.answer, "answer"));
  if (data.matched_prompt) target.append(element("p", "Matched: " + data.matched_prompt, "match"),
    element("p", "Similarity: " + data.similarity.toFixed(3), "match"));
}
document.getElementById("paraphrase").addEventListener("click", () => {
  document.getElementById("prompt").value = "Is the monthly plan refundable?";
  document.getElementById("prompt").focus();
});
form.addEventListener("submit", async event => {
  event.preventDefault();
  submit.disabled = true;
  status.textContent = "Measuring both request paths…";
  status.className = "";
  try {
    const response = await fetch("/api/compare", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({prompt: document.getElementById("prompt").value,
        threshold: Number(document.getElementById("threshold").value),
        ttl_ms: Math.round(Number(document.getElementById("ttl").value) * 1000)})});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Comparison failed.");
    render(document.getElementById("direct"), result.direct);
    render(document.getElementById("cached"), result.cached);
    status.textContent = result.cached.source === "cache" ? "Cache hit. This path reused an earlier answer." : "Cache miss. The generated answer is now stored.";
  } catch (error) {
    status.textContent = error.message;
    status.className = "error";
  } finally { submit.disabled = false; }
});
fetch("/api/settings").then(response => {
  if (!response.ok) throw new Error("Configuration could not be loaded.");
  return response.json();
}).then(settings => {
  document.getElementById("configuration").textContent = settings.cache + " / " + settings.model + " / Scope: " + settings.scope;
  document.getElementById("mode-note").textContent = settings.model === "Local deterministic demo"
    ? "Demo mode uses a fixed answer policy, word-count usage estimates, and an intentional 80 ms generation pause. These measured timings are for this demonstration, not a model benchmark."
    : "Generation uses your configured local Ollama model. Token counts are reported by Ollama; missing counts remain unreported.";
  status.textContent = "Ready. Start with the first question to warm the cache.";
}).catch(error => { status.textContent = error.message; status.className = "error"; });

