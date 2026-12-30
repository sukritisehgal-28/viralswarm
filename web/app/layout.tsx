import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Viral Swarm Radar",
  description: "Watches the news and Bluesky for people, pets and memes that are suddenly everywhere.",
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return <html lang="en"><body>{children}</body></html>;
}
