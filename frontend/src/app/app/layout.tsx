"use client";

import { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Books, SidebarSimple } from "@phosphor-icons/react";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { PaperSidebar } from "@/components/app-shell/paper-sidebar";
import { ThemeToggle } from "@/components/app-shell/theme-toggle";
import { UploadJobsProvider } from "@/hooks/use-upload-jobs";
import { Logo } from "@/components/logo";
import { SITE } from "@/lib/site";
import { cn } from "@/lib/utils";

const APP_NAV = [
  { href: "/app", label: "Ask" },
  { href: "/app/experiments", label: "Experiments" },
  { href: "/app/system", label: "System" },
] as const;

export default function AppLayout({ children }: LayoutProps<"/app">) {
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [mobileLibraryOpen, setMobileLibraryOpen] = useState(false);
  const pathname = usePathname();

  return (
    <div className="flex h-dvh flex-col bg-paper">
      <a
        href="#workspace"
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-card focus:px-3 focus:py-2 focus:text-sm focus:text-ink focus:ring-2 focus:ring-verified"
      >
        Skip to content
      </a>

      <header className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-ink/12 px-3 sm:px-4 dark:border-ink/20">
        <div className="flex min-w-0 items-center gap-1">
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={() => setSidebarOpen((open) => !open)}
            aria-label={sidebarOpen ? "Hide paper library" : "Show paper library"}
            aria-pressed={sidebarOpen}
            className="hidden lg:inline-flex"
          >
            <SidebarSimple size={18} weight="regular" />
          </Button>
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={() => setMobileLibraryOpen(true)}
            aria-label="Open paper library"
            className="lg:hidden"
          >
            <Books size={18} weight="regular" />
          </Button>
          <Link
            href="/"
            aria-label={`${SITE.name} home`}
            className="min-w-0 rounded focus-visible:ring-2 focus-visible:ring-verified focus-visible:outline-none"
          >
            <Logo compact />
          </Link>
        </div>

        <div className="flex items-center gap-2 sm:gap-4">
          <nav aria-label="Workspace" className="flex items-center gap-1 sm:gap-4">
            {APP_NAV.map((item) => (
              <Link
                key={item.href}
                href={item.href}
                aria-current={pathname === item.href ? "page" : undefined}
                className={cn(
                  "rounded px-2 py-1 text-sm transition-colors focus-visible:ring-2 focus-visible:ring-verified focus-visible:outline-none",
                  pathname === item.href ? "font-medium text-ink" : "text-mist hover:text-ink",
                )}
              >
                {item.label}
              </Link>
            ))}
          </nav>
          <ThemeToggle />
        </div>
      </header>

      <UploadJobsProvider>
        <div className="flex min-h-0 flex-1 overflow-hidden">
          {/* The library is a persistent column from `lg` up, and the same
              component inside a sheet below it. Previously it was simply
              hidden under `sm`, which left a phone with no way to see, open
              or delete a paper at all. */}
          <aside
            aria-label="Paper library"
            className={cn(
              "hidden shrink-0 flex-col overflow-hidden border-ink/12 transition-[width] duration-200 lg:flex dark:border-ink/20",
              sidebarOpen ? "lg:w-72 lg:border-r" : "lg:w-0 lg:border-r-0",
            )}
          >
            <div className="flex h-full w-72 flex-col">
              <PaperSidebar />
            </div>
          </aside>

          <Sheet open={mobileLibraryOpen} onOpenChange={setMobileLibraryOpen}>
            <SheetContent side="left" className="flex w-[85vw] flex-col p-0 sm:max-w-sm lg:hidden">
              <SheetHeader className="shrink-0">
                <SheetTitle>Paper library</SheetTitle>
              </SheetHeader>
              <div className="flex min-h-0 flex-1 flex-col">
                <PaperSidebar />
              </div>
            </SheetContent>
          </Sheet>

          <main id="workspace" className="flex min-w-0 flex-1 flex-col overflow-hidden">
            {children}
          </main>
        </div>
      </UploadJobsProvider>
    </div>
  );
}
