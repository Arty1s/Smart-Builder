/** Things worth building, dealt in a shuffled order so each one is new until the deck runs out. */
export type Idea = { category: "build" | "research" | "write" | "analyze"; title: string; prompt: string };

export const IDEAS: Idea[] = [
  { category: "build", title: "A booking page for a small business", prompt: "Build a booking page for a small barbershop: services with prices, a day and time picker, and a confirmation screen. Return one HTML file with CSS and JavaScript." },
  { category: "build", title: "An invoice generator", prompt: "Write a small web app for freelancers that turns a client name, line items and a tax rate into a clean printable invoice. Return one HTML file." },
  { category: "build", title: "A script that tidies a messy folder", prompt: "Write a Python script that sorts my downloads folder by file type and month, shows a preview first, and never deletes anything. Add short usage steps." },
  { category: "build", title: "A habit tracker", prompt: "Build a habit tracker for my phone's browser: add habits, tick them off each day, and see the last 30 days. Save data in the browser. Return one HTML file." },
  { category: "build", title: "A price-drop checker", prompt: "Design a Python script that checks a list of product pages for me once a day and emails me when a price falls. Explain how to schedule it, then give the code." },
  { category: "build", title: "A quiz on any topic", prompt: "Build a quiz page for students with 10 questions on the solar system, instant feedback after each answer and a score at the end. Return one HTML file." },
  { category: "research", title: "If your idea already exists", prompt: "I want to build a meal planner for people who hate cooking. List the kinds of products that already do this, what they get wrong, and the gap I could fill, as a table." },
  { category: "research", title: "How anything works, from zero", prompt: "Teach me how solar panels work, for a complete beginner, in five short steps. End with three questions that check whether I understood." },
  { category: "research", title: "If you should rent or buy", prompt: "Compare renting and buying a home for someone who may move within five years. Give a table of costs and risks, then the one question that decides it." },
  { category: "research", title: "How to learn a skill in 30 days", prompt: "Make a 30-day plan for a beginner to learn basic video editing in 30 minutes a day. Give each week a goal and something finished to show for it." },
  { category: "write", title: "A landing page that sells", prompt: "Write landing page copy for a language tutor who teaches busy adults: a headline, three benefits, answers to two doubts and a call to action. Keep the tone warm and plain." },
  { category: "write", title: "The email you keep putting off", prompt: "Draft a short, friendly email to a client whose invoice is two weeks late. Keep the relationship warm but make the deadline clear." },
  { category: "write", title: "A week of posts", prompt: "Write seven short social posts for a home bakery, one for each day, each with a different angle and no hashtags. Put them in a table." },
  { category: "write", title: "A sharper CV", prompt: "Rewrite my CV summary for a junior marketing job so it leads with results, in under 80 words. Ask me for the three facts you need first." },
  { category: "write", title: "The first page of a story", prompt: "Write the first page of a mystery set on a night train, for adult readers, in under 300 words. End on a line that makes it hard to stop." },
  { category: "analyze", title: "Where your money goes", prompt: "Make a simple monthly budget plan for someone earning 3,000 a month who wants to save 20%. Show it as a table and flag the two easiest cuts." },
  { category: "analyze", title: "What to charge for something you sell", prompt: "Help me price a handmade candle that costs 4 to make. Compare three pricing approaches for a small online shop in a table, then recommend one." },
  { category: "analyze", title: "If a side project could pay", prompt: "Build a simple 12-month forecast for a newsletter with 200 readers growing 10% a month and 3% paying 5 a month. Show the table and the assumption that matters most." },
  { category: "analyze", title: "What to ask your data", prompt: "I run a small online shop and have a CSV of orders. List the five questions worth answering first, why each matters, and the chart for each." },
];

export function shuffled<T>(items: T[], random: () => number = Math.random): T[] {
  const out = [...items];
  for (let i = out.length - 1; i > 0; i--) {
    const j = Math.floor(random() * (i + 1));
    [out[i], out[j]] = [out[j], out[i]];
  }
  return out;
}
