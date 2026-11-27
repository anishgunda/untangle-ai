import type { Metadata } from "next";
import { WorkspaceGate } from "@/components/common";
import { Savings } from "@/features/savings/savings";

export const metadata: Metadata = { title: "Savings" };
export default function Page() { return <WorkspaceGate><Savings /></WorkspaceGate>; }
