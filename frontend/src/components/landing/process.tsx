const STEPS = [
  {
    number: "01",
    title: "Upload",
    body: "Drop in a PDF. Its metadata is extracted, the text split into passages, and each one embedded and indexed — as a background job you can watch.",
  },
  {
    number: "02",
    title: "Ask",
    body: "Ask in plain language. Dense, lexical or hybrid retrieval finds candidate passages, and a cross-encoder reranks them before any reach the model.",
  },
  {
    number: "03",
    title: "Verify",
    body: "Read a grounded answer. Every citation opens the exact passage behind it, and the retrieved evidence is there to inspect alongside.",
  },
] as const;

export function Process() {
  return (
    <section id="how-it-works" className="scroll-mt-16 border-t border-line py-20">
      <div className="mx-auto max-w-6xl px-6">
        <h2 className="font-wordmark text-2xl font-semibold tracking-[-0.015em] text-ink sm:text-3xl">
          How it works
        </h2>
        <div className="mt-10 grid grid-cols-1 gap-x-8 gap-y-10 sm:grid-cols-3">
          {STEPS.map((step) => (
            <div key={step.number}>
              <div className="font-mono text-sm text-verified">{step.number}</div>
              <h3 className="mt-2 text-lg font-medium text-ink">{step.title}</h3>
              <p className="mt-1.5 text-[15px] leading-relaxed text-mist">{step.body}</p>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
