import Link from "next/link";
import { ArrowRight } from "lucide-react";
import Mascot from "@/components/chat/Mascot";

/** Closing section: "Don't trust us blindly either" set as an optician's chart. */
const BIG = ["Don't", "trust us", "blindly", "either."];
const SMALL = ["Compare the results", "See the costs", "Decide for yourself"];
const ACUITY = ["20/200", "20/100", "20/70", "20/50", "20/40", "20/30", "20/20"];

export default function EyeChart() {
  return (
    <div className="lx-eye">
      <div className="lx-eye-box">
        <div className="lx-eye-chart">
          <h2>
            {BIG.map((t, i) => (
              <span key={t} className={`lx-eye-row lx-eye-${i + 1}`} data-l={ACUITY[i]} data-r={i + 1}>
                {t}{" "}
              </span>
            ))}
          </h2>
          {SMALL.map((t, i) => (
            <p key={t} className={`lx-eye-row lx-eye-${i + 5}`} data-l={ACUITY[i + 4]} data-r={i + 5}>
              {t}
            </p>
          ))}
        </div>
      </div>
      <div className="lx-eye-side">
        <div className="lx-eye-act">
          <Link href="/login?mode=register" className="lx-btn lx-btn-primary">
            Start for free <ArrowRight size={17} />
          </Link>
          <Link href="/pricing" className="lx-btn lx-btn-ghost">
            View pricing
          </Link>
          <p>No credit card required.</p>
        </div>
        <Mascot size={460} alt="" className="lx-eye-owl" />
      </div>
    </div>
  );
}
