/** Plan facts for the public pages. Keep in step with backend/app/services/billing.py. */
export type PlanInfo = { plan: string; name: string; price: number; who: string; modes: string[] };

export const PLANS: PlanInfo[] = [
  {
    plan: "basic",
    name: "Basic",
    price: 9.99,
    who: "One model per task, picked for the job. Every new account starts here.",
    modes: ["Single model"],
  },
  {
    plan: "pro",
    name: "Pro",
    price: 19.99,
    who: "For bigger jobs that need a planner, a doer and a reviewer.",
    modes: ["Single model", "Same-model agents"],
  },
  {
    plan: "ultra",
    name: "Ultra",
    price: 39.99,
    who: "Different models take the parts they're best at, and Skept can choose how to split the work.",
    modes: ["Single model", "Same-model agents", "Multi-model agents", "Automatic mode"],
  },
];
