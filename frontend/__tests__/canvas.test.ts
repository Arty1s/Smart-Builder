import { extractBuilds, isWholeBuild, previewDocument } from "@/lib/canvas";

const say = (content: string) => extractBuilds([{ id: "1", role: "assistant", content }]);

describe("canvas", () => {
  it("puts the styles and script of an answer into its page", () => {
    const [b, ...rest] = say(
      "```html\n<html><head><title>Lamp shop</title></head><body><h1>Hi</h1></body></html>\n```\n```css\nh1{color:red}\n```\n```js\nalert$1()\n```"
    );
    expect(rest).toHaveLength(0);
    expect(b.title).toBe("Lamp shop");
    expect(b.code).toMatch(/<style>\nh1\{color:red\}\n<\/style>\n<\/head>/);
    expect(b.code).toContain("<script>\nalert$1()\n</script>\n</body>");
    expect(isWholeBuild(b)).toBe(true);
  });

  it("finds graphics and React components, and leaves other code alone", () => {
    expect(say("```xml\n<svg></svg>\n```")[0].language).toBe("svg");
    expect(say("```tsx\nexport default function Card() { return <p/> }\n```")[0].title).toBe("Card");
    expect(say("```python\nprint('<html>')\n```")).toEqual([]);
  });

  it("keeps component code inside its script, and blocks requests", () => {
    const doc = previewDocument("jsx", 'export default () => "</script><script>steal()</script>"');
    expect(doc).not.toContain("<script>steal()");
    expect(doc).toContain("default-src 'none'");
    expect(doc).toContain("form-action 'none'");
    expect(doc).not.toContain("connect-src");
  });
});
