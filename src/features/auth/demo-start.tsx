import { Play } from "lucide-react";
import { Button } from "@/components/ui/button";

export function DemoStart({ error }: { error?: string }) {
  return <form method="post" action="/api/v1/demo/session">
    <Button type="submit" variant="primary"><Play size={15} /> Try Interactive Demo</Button>
    {error && <p className="field-error" role="alert">{error === "busy" ? "Too many demo requests. Try again shortly." : "The demo could not be opened. Try again shortly."}</p>}
  </form>;
}
