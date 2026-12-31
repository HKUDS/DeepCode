import { Highlight, themes } from "prism-react-renderer";
import type { AnchorHTMLAttributes, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import ReactMarkdown, { defaultUrlTransform, type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

import { useDarkMode } from "../../app/useDarkMode";
import { CopyButton } from "../../components/CopyButton";
import { linkedFile, useOpenFile, useSessionFolder } from "./sessionFolder";
import styles from "./MarkdownContent.module.css";

interface MarkdownContentProps {
  children: string;
  compact?: boolean;
}

interface CodeBlockProps {
  code: string;
  language: string;
}

function CodeBlock({ code, language }: CodeBlockProps) {
  const { t } = useTranslation();
  const darkMode = useDarkMode();

  return (
    <figure className={styles.codeBlock}>
      <figcaption>
        <span>{language || "text"}</span>
        <CopyButton text={code} label={t("markdown.copyCode", "Copy code")} />
      </figcaption>
      <Highlight
        theme={darkMode ? themes.vsDark : themes.github}
        code={code}
        language={language || "text"}
      >
        {({ tokens, getLineProps, getTokenProps }) => (
          <pre>
            {tokens.map((line, lineIndex) => (
              <span {...getLineProps({ line })} key={lineIndex}>
                {line.map((token, tokenIndex) => (
                  <span {...getTokenProps({ token })} key={tokenIndex} />
                ))}
                {"\n"}
              </span>
            ))}
          </pre>
        )}
      </Highlight>
    </figure>
  );
}

/** The web in a new tab, a file of the project in the review panel; no link leads nowhere. */
function MarkdownLink({
  href = "",
  children,
  ...props
}: AnchorHTMLAttributes<HTMLAnchorElement>) {
  const file = linkedFile(href, useSessionFolder());
  const openFile = useOpenFile();
  if (!/^(https?|mailto):/i.test(href)) {
    // A footnote's number points into this text.
    if (href.startsWith("#")) return <>{children}</>;
    if (!file || !openFile) return <code>{children}</code>;
    return (
      <button
        type="button"
        className={styles.fileLink}
        title={file}
        onClick={() => openFile(file)}
      >
        {children}
      </button>
    );
  }
  return (
    <a
      {...props}
      href={href}
      target="_blank"
      rel="noreferrer noopener"
    >
      {children}
    </a>
  );
}

// Made once: with new functions on each render React would replace every link
// and code block with each piece of streamed text, also under a mouse press.
const COMPONENTS: Components = {
  a: ({ node, ...props }) => {
    void node;
    return <MarkdownLink {...props} />;
  },
  pre: ({ children: preChildren }) => <>{preChildren}</>,
  code: ({ node, className, children: codeChildren, ...props }) => {
    void node;
    const code = String(codeChildren).replace(/\n$/, "");
    const language = /language-([\w-]+)/.exec(className ?? "")?.[1] ?? "";
    const block = Boolean(language) || String(codeChildren).includes("\n");
    if (block) {
      return <CodeBlock code={code} language={language} />;
    }
    return (
      <code {...props} className={className}>
        {codeChildren as ReactNode}
      </code>
    );
  },
};

export function MarkdownContent({
  children,
  compact = false,
}: MarkdownContentProps) {
  return (
    <div className={styles.markdown} data-compact={compact}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        // MarkdownLink decides what a link may do, paths like `app.py:3` included.
        urlTransform={(url, key) => (key === "href" ? url : defaultUrlTransform(url))}
        components={COMPONENTS}
      >
        {children}
      </ReactMarkdown>
    </div>
  );
}
