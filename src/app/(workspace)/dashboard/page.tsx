import type { Metadata } from "next";
import { WorkspaceGate } from "@/components/common";
import { Dashboard } from "@/features/dashboard/dashboard";

export const metadata: Metadata = { title: "Overview" };
export default function Page() { return <WorkspaceGate><Dashboard /></WorkspaceGate>; }
