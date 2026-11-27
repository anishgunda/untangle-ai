import type { Metadata } from "next";
import { WorkspaceGate } from "@/components/common";
import { Settings } from "@/features/settings/settings";

export const metadata: Metadata = { title: "Settings" };
export default function Page() { return <WorkspaceGate><Settings /></WorkspaceGate>; }
