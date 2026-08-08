import { LandingNav } from "@/components/landing/nav";
import { Hero } from "@/components/landing/hero";
import { Process } from "@/components/landing/process";
import { Capabilities } from "@/components/landing/capabilities";
import { Footer } from "@/components/landing/footer";

export default function Home() {
  return (
    <div className="flex min-h-full flex-1 flex-col bg-paper">
      <LandingNav />
      <main className="flex-1">
        <Hero />
        <Process />
        <Capabilities />
      </main>
      <Footer />
    </div>
  );
}
