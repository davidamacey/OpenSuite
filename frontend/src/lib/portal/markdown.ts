// The part of Markdown an answer is shown with. marked's lexer reads the text into tokens
// (https://marked.js.org/using_pro#lexer); no HTML is made of them. Whatever is not in the part
// (HTML, links, images, tables, code) stays as the words that were written.
import { lexer, type Token, type Tokens } from 'marked';
import { citeSegments } from './ask';

export type Inline =
  { text: string } | { cite: number } | { break: true } | { mark: 'strong' | 'em'; of: Inline[] };

export type Block =
  | { kind: 'paragraph' | 'verbatim'; of: Inline[] }
  | { kind: 'list'; ordered: boolean; start: number; items: Block[][] };

function inlines(tokens: Token[], count: number): Inline[] {
  const parts: Inline[] = [];
  // Words the lexer split are joined again, so a citation is found whole.
  let words = '';
  const flush = () => {
    parts.push(...citeSegments(words, count));
    words = '';
  };
  for (const token of tokens) {
    if (token.type === 'strong' || token.type === 'em') {
      flush();
      parts.push({ mark: token.type, of: inlines(token.tokens ?? [], count) });
    } else if (token.type === 'br') {
      flush();
      parts.push({ break: true });
    } else {
      words += token.type === 'text' || token.type === 'escape' ? token.text : token.raw;
    }
  }
  flush();
  return parts;
}

function blocks(tokens: Token[], count: number): Block[] {
  return tokens.flatMap((token): Block[] => {
    switch (token.type) {
      case 'space':
        return [];
      case 'list': {
        const list = token as Tokens.List;
        const items = list.items.map((item) => blocks(item.tokens, count));
        return [{ kind: 'list', ordered: list.ordered, start: Number(list.start) || 1, items }];
      }
      // A heading is read as a line like any other. Half-written text can pass for one.
      case 'heading':
      case 'paragraph':
      case 'text':
        return [{ kind: 'paragraph', of: inlines(token.tokens ?? [token], count) }];
      default:
        return [{ kind: 'verbatim', of: citeSegments(token.raw.trimEnd(), count) }];
    }
  });
}

/** The answer's blocks, with `[2]` made into citations of the `count` moments. */
export function answerBlocks(answer: string, count: number): Block[] {
  // `breaks`: a new line in the answer is a new line on the page. It needs `gfm`, and options
  // given here replace the defaults instead of adding to them.
  return blocks(lexer(answer, { gfm: true, breaks: true }), count);
}
