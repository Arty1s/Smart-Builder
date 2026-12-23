import { GitBranch, Layers, ListChecks, PackageCheck, ScanSearch, ShieldCheck, Users, Zap } from "lucide-react";

/**
 * The six-step pipeline with live wires: the nodes light up in order and dots
 * travel the wires while the section is on screen (`data-live`, see fx.ts).
 * Desktop draws it on one 1200 x 390 stage; below 1024px it becomes a track.
 */
const STEPS = [
  { n: 1, icon: ScanSearch, title: "Analyze", body: "Reads what you want, how hard it is and which tools it needs.", x: 0 },
  { n: 2, icon: ListChecks, title: "Plan", body: "Splits the work into parts and sees what depends on what.", x: 175 },
  { n: 3, icon: GitBranch, title: "Route", body: "Scores every model on quality, cost, speed and fit.", x: 350 },
  { n: 4, icon: Zap, title: "Execute", body: "Runs one model, a team of the same model, or several at once.", x: 530 },
  { n: 5, icon: ShieldCheck, title: "Validate", body: "Checks the result, and runs tests where there are any.", x: 880 },
  { n: 6, icon: PackageCheck, title: "Deliver", body: "Hands back the result, with a receipt.", x: 1050 },
];

const LANES = [
  { icon: Zap, title: "Single model", body: "Fast and low cost", y: 190 },
  { icon: Users, title: "Same-model agents", body: "More structure", y: 262 },
  { icon: Layers, title: "Multi-model agents", body: "Best fit for each part", y: 334 },
];

const W = 1200;
const H = 390;
const Y = 262;
const NODE = 64;
const LANE_X = 530;
const LANE_W = 250;

const WIRES = [
  `M${NODE} ${Y} H175`,
  `M${175 + NODE} ${Y} H350`,
  ...LANES.map(({ y }) => `M${350 + NODE} ${Y} C474 ${Y} 470 ${y} ${LANE_X} ${y}`),
  ...LANES.map(({ y }) => `M${LANE_X + LANE_W} ${y} C836 ${y} 824 ${Y} 880 ${Y}`),
  `M${880 + NODE} ${Y} H1050`,
];

const pct = (v: number, of: number) => `${(v / of) * 100}%`;

function Lanes() {
  return (
    <>
      {LANES.map(({ icon: Icon, title, body, y }) => (
        <div key={title} className="lx-lane" style={{ ["--y" as string]: pct(y - 29, H) }}>
          <Icon size={20} strokeWidth={1.8} />
          <div>
            {title}
            <small>{body}</small>
          </div>
        </div>
      ))}
    </>
  );
}

export default function Pipeline() {
  return (
    <div className="lx-pipe" data-live>
      <svg viewBox={`0 0 ${W} ${H}`} aria-hidden="true">
        {WIRES.map((d, i) => (
          <g key={d}>
            <path d={d} />
            <circle r="4.5">
              <animateMotion dur="1.8s" begin={`${-(i % 3) * 0.6}s`} repeatCount="indefinite" path={d} />
            </circle>
          </g>
        ))}
      </svg>
      <ol>
        {STEPS.map(({ n, icon: Icon, title, body, x }, i) => (
          <li
            key={title}
            className={title === "Execute" ? "is-exec" : ""}
            style={{ ["--x" as string]: pct(x, W), ["--w" as string]: pct(title === "Execute" ? LANE_W : 150, W), ["--i" as string]: i }}
          >
            <div className="lx-node">
              <Icon size={26} strokeWidth={1.75} />
            </div>
            <div className="lx-step">
              <h3>
                <span>{n}</span> {title}
              </h3>
              <p>{body}</p>
            </div>
            {title === "Execute" && <Lanes />}
          </li>
        ))}
      </ol>
    </div>
  );
}
