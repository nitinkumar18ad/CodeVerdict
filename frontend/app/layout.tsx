import "@fontsource-variable/geist/index.css";
import "@fontsource-variable/geist-mono/index.css";
import "./globals.css";
export const metadata = {
  title: "RepoLens AI · Code review",
  description:
    "Trace static analysis findings back to a specific GitHub revision.",
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
