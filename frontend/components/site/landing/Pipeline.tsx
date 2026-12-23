/**
 * The six steps as one example run on a shared time axis: each row is a step,
 * each bar is when it worked. The bars fill once when the section comes on
 * screen (`data-live`, see fx.ts) and are simply full without motion.
 */
type Bar = { from: number; to: number; label: string };

/** Seconds of the example run. */
const TOTAL = 15;

const STEPS: { title: string; body: string; bars: Bar[] }[] = [
  { title: "Analyze", body: "Reads what you want, how hard it is and which tools it needs.", bars: [{ from: 0, to: 1.2, label: "Code task, medium" }] },
  { title: "Plan", body: "Splits the work into parts and sees what depends on what.", bars: [{ from: 1.2, to: 3, label: "Two parts, one review" }] },
  { title: "Route", body: "Scores every model on quality, cost, speed and fit.", bars: [{ from: 3, to: 3.9, label: "Model B, then C to review" }] },
  {
    title: "Execute",
    body: "Runs one model, a team of the same model, or several at once.",
    bars: [
      { from: 3.9, to: 10.6, label: "Model B, code" },
      { from: 3.9, to: 9.4, label: "Model B, tests" },
    ],
  },
  { title: "Validate", body: "Runs the tests and has a second model check the first.", bars: [{ from: 10.6, to: 14, label: "Model C, tests pass" }] },
  { title: "Deliver", body: "Hands back the result, with a receipt.", bars: [{ from: 14, to: 15, label: "Done, $0.68" }] },
];

export default function Pipeline() {
  return (
    <div className="lx-pipe" data-live>
      <div className="lx-pipe-axis" aria-hidden="true">
        <span>One example run</span>
        <div>
          {[0, 5, 10, 15].map((s) => (
            <i key={s} style={{ left: `${(s / TOTAL) * 100}%` }}>
              {s}s
            </i>
          ))}
        </div>
      </div>
      <ol>
        {STEPS.map(({ title, body, bars }, i) => (
          <li key={title}>
            <h3>
              <span>{i + 1}</span> {title}
            </h3>
            <p>{body}</p>
            <div className="lx-lanes">
              {bars.map((b) => {
                const long = b.to - b.from > 4;
                const late = !long && b.from > TOTAL / 2;
                return (
                  <div key={b.label} className={`lx-run-lane ${long ? "is-long" : late ? "is-late" : ""}`}>
                    <i
                      style={{
                        left: `${(b.from / TOTAL) * 100}%`,
                        width: `${((b.to - b.from) / TOTAL) * 100}%`,
                        ["--s" as string]: b.from / TOTAL,
                        ["--w" as string]: (b.to - b.from) / TOTAL,
                      }}
                    />
                    <span style={late ? { right: `${(1 - b.from / TOTAL) * 100}%` } : { left: `${((long ? b.from : b.to) / TOTAL) * 100}%` }}>
                      {b.label}
                    </span>
                  </div>
                );
              })}
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
}
