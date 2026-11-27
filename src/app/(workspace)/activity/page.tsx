import type { Metadata } from "next";
import { WorkspaceGate } from "@/components/common";
import { Activity } from "@/features/activity/activity";

export const metadata: Metadata = { title: "Activity" };
export default function Page() { return <WorkspaceGate><Activity /></WorkspaceGate>; }
