import { siteFacts } from "@/content/fill";
import { llmsText } from "@/content/llms";

export function GET() {
  return new Response(llmsText(siteFacts("en")), { headers: { "Content-Type": "text/plain; charset=utf-8" } });
}
