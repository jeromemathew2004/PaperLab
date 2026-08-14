import Link from "next/link";
import { GithubLogo } from "@phosphor-icons/react/dist/ssr";
import { Logo } from "@/components/logo";
import { SITE } from "@/lib/site";

const PRODUCT_LINKS = [
  { label: "How it works", href: "#how-it-works" },
  { label: "Capabilities", href: "#capabilities" },
  { label: "Open the workspace", href: "/app" },
] as const;

const SYSTEM_LINKS = [
  { label: "Active configuration", href: "/app/system" },
  { label: "Evaluation runs", href: "/app/experiments" },
] as const;

/** A fixed dark surface in both themes, so the page ends on a deliberate
 * band of contrast rather than a second copy of the canvas. The colours are
 * literal rather than `bg-ink`/`text-paper`: those tokens invert with the
 * theme, which would flip this to a *light* footer under a dark page --
 * the opposite of the intent.
 *
 * The link columns were previously Product / Resources / Company / Legal
 * with fourteen `href="#"` placeholders — Pricing, Careers, a Blog, a Help
 * centre, three social accounts. On a project whose entire pitch is that
 * every claim resolves to a real source, a footer advertising a company
 * that does not exist is the one thing on the page that cannot survive
 * being clicked. What is left is what actually goes somewhere. */
export function Footer() {
  return (
    <footer className="bg-[#1a1917] text-[#eceae4]">
      <div className="mx-auto max-w-6xl px-6 py-12">
        <div className="grid grid-cols-1 gap-x-8 gap-y-10 sm:grid-cols-4">
          <div className="sm:col-span-2">
            <Link
              href="/"
              className="inline-flex rounded focus-visible:ring-2 focus-visible:ring-[#6ea8cd] focus-visible:outline-none"
            >
              <Logo tone="inverted" />
            </Link>
            <p className="mt-3 max-w-xs text-sm leading-relaxed text-[#eceae4]/60">
              Retrieval-augmented question answering over research papers, built to be measured
              rather than demonstrated.
            </p>
            <Link
              href={SITE.githubUrl}
              target="_blank"
              rel="noreferrer"
              className="mt-4 inline-flex items-center gap-2 rounded-full bg-[#eceae4]/10 px-3 py-1.5 text-sm text-[#eceae4]/80 transition-colors hover:bg-[#eceae4]/20 hover:text-[#eceae4] focus-visible:ring-2 focus-visible:ring-[#6ea8cd] focus-visible:outline-none"
            >
              <GithubLogo size={15} weight="fill" />
              Source on GitHub
            </Link>
          </div>

          <FooterColumn title="Product" links={PRODUCT_LINKS} />
          <FooterColumn title="System" links={SYSTEM_LINKS} />
        </div>

        <div className="mt-10 border-t border-[#eceae4]/10 pt-6 text-xs text-[#eceae4]/50">
          <p>
            © {new Date().getFullYear()} {SITE.name}. Answers are generated and should be checked
            against their cited passages.
          </p>
        </div>
      </div>
    </footer>
  );
}

function FooterColumn({
  title,
  links,
}: {
  title: string;
  links: readonly { label: string; href: string }[];
}) {
  return (
    <div>
      <h2 className="text-xs font-medium tracking-wide text-[#eceae4]/50 uppercase">{title}</h2>
      <ul className="mt-3 flex flex-col gap-2.5">
        {links.map((link) => (
          <li key={link.label}>
            <Link
              href={link.href}
              className="rounded text-sm text-[#eceae4]/70 transition-colors hover:text-[#eceae4] focus-visible:ring-2 focus-visible:ring-[#6ea8cd] focus-visible:outline-none"
            >
              {link.label}
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
