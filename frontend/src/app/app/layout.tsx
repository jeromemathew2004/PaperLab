"use client";

import { useState } from "react";
import Link from "next/link";
import { SidebarSimple } from "@phosphor-icons/react";
import { Button } from "@/components/ui/button";
import { PaperSidebar } from "@/components/app-shell/paper-sidebar";
import { ThemeToggle } from "@/components/app-shell/theme-toggle";
import { UploadJobsProvider } from "@/hooks/use-upload-jobs";
import { SITE } from "@/lib/site";
import { cn } from "@/lib/utils";

export default function AppLayout({ children }: LayoutProps<"/app">) {
  const [sidebarOpen, setSidebarOpen] = useState(true);

  return (
    <div className="flex h-dvh flex-col bg-paper">
      <header className="flex h-14 shrink-0 items-center justify-between border-b border-ink/12 px-4 dark:border-ink/20">
        <div className="flex items-center gap-1">
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={() => setSidebarOpen((open) => !open)}
            aria-label={sidebarOpen ? "Hide paper library" : "Show paper library"}
            aria-pressed={sidebarOpen}
            className="hidden sm:inline-flex"
          >
            <SidebarSimple size={18} weight="regular" />
          </Button>
          <Link href="/" className="font-wordmark text-2xl font-semibold text-ink">
            {SITE.name}
          </Link>
        </div>
        <ThemeToggle />
      </header>

      <UploadJobsProvider>
        <div className="flex flex-1 overflow-hidden">
          <aside
            className={cn(
              "hidden shrink-0 flex-col overflow-hidden border-ink/12 transition-[width] duration-200 dark:border-ink/20 sm:flex",
              sidebarOpen ? "sm:w-72 sm:border-r" : "sm:w-0 sm:border-r-0",
            )}
          >
            <div className="w-72">
              <PaperSidebar />
            </div>
          </aside>

          <main className="flex flex-1 flex-col overflow-hidden">{children}</main>
        </div>
      </UploadJobsProvider>
    </div>
  );
}
