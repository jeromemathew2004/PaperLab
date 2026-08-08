const STEPS = [
  {
    number: "01",
    title: "Upload",
    body: "Drop in a PDF. It's parsed, chunked, and indexed in seconds.",
  },
  {
    number: "02",
    title: "Ask",
    body: "Ask in plain language. Dense, lexical, and hybrid retrieval find the right passages.",
  },
  {
    number: "03",
    title: "Verify",
    body: "Read a grounded answer. Every citation opens the exact source text.",
  },
] as const;

export function Process() {
  return (
    <section id="how-it-works" className="scroll-mt-16 border-t border-line py-20">
      <div className="mx-auto max-w-6xl px-6">
        <h2 className="text-2xl font-normal tracking-[-0.015em] text-ink sm:text-3xl">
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
