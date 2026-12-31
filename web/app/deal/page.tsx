import type { Metadata } from "next";
import { Deal } from "@/components/Deal";

export const metadata: Metadata = {
  title: "Your deal",
  description: "A private page for one side of one deal.",
  robots: { index: false, follow: false },
};

export default function Page() {
  return <div className="viz-root deal"><Deal /></div>;
}
