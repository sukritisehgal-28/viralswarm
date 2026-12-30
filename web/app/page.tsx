"use client";
import { useEffect, useState } from "react";
import { Live } from "@/components/Live";
import { ReplayView } from "@/components/ReplayView";

type Tab = "live" | "replay";

export default function Page() {
  const [tab, setTab] = useState<Tab>("live");
  useEffect(() => {
    const read = () => setTab(location.hash.startsWith("#replay") ? "replay" : "live");
    read();
    addEventListener("hashchange", read);
    return () => removeEventListener("hashchange", read);
  }, []);
  return (
    <div className="viz-root">
      <header className="top">
        <h1>Viral Swarm Radar</h1>
        <nav aria-label="Views">
          <a href="#live" aria-current={tab === "live" ? "page" : undefined}>Live now</a>
          <a href="#replay" aria-current={tab === "replay" ? "page" : undefined}>Past cases</a>
        </nav>
      </header>
      <main>{tab === "live" ? <Live /> : <ReplayView />}</main>
    </div>
  );
}
