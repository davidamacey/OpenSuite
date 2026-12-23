import { render } from 'svelte/server';
import { describe, expect, it } from 'vitest';
import { newAsk } from '../../portal/ask';
import type { Moment } from '../../portal/types';
import AskAnswer from './AskAnswer.svelte';

const moments = ['Front door', 'Driveway'].map((title) => ({ asset: { title } }) as Moment);

// Without the marks Svelte leaves for hydration, which sit between the elements.
const shown = (text: string) =>
  render(AskAnswer, {
    props: { answer: { ...newAsk(), phase: 'done', moments, text } }
  }).body.replace(/<!--.*?-->/g, '');

const CITE = (n: number) => new RegExp(`<a[^>]*href="#source-${n}"[^>]*>\\s*${n}\\s*</a>`);

describe('AskAnswer, the Markdown the model writes', () => {
  it('shows bold and italic words, not their marks', () => {
    const body = shown('**Monday at 18:33:** the _back_ door.');
    expect(body).toMatch(/<strong>Monday at 18:33:<\/strong>/);
    expect(body).toMatch(/<em>back<\/em>/);
    expect(body).not.toContain('**');
  });

  it('keeps a new line, and leaves a table as it was written', () => {
    expect(shown('Front door\nDriveway')).toMatch(/Front door<br\s*\/?>Driveway/);
    expect(shown('| a |\n|---|\n| 1 |')).toMatch(/<p class="verbatim[^"]*">\| a \|\n/);
  });

  it('shows bullet and numbered lists', () => {
    const bullets = shown('Seen:\n\n- once\n- twice');
    expect(bullets).toMatch(/<ul[^>]*>.*<li[^>]*>.*once.*<li[^>]*>.*twice.*<\/ul>/s);
    expect(bullets).not.toContain('- once');
    expect(shown('3. third\n4. fourth')).toMatch(/<ol[^>]*start="3"/);
  });

  it('keeps a citation inside a list item and bold words a link to its card', () => {
    const body = shown('- At the door [1]\n- **At the drive [2]**');
    expect(body).toMatch(CITE(1));
    expect(body).toMatch(CITE(2));
    expect(body).toContain('aria-label="Source 1: Front door"');
    expect(body).not.toContain('[1]');
  });

  it('cites a number that opens a line, which Markdown could take for a link definition', () => {
    expect(shown('[1]: yesterday')).toMatch(CITE(1));
  });

  it('leaves HTML, links, images and heading marks without effect', () => {
    const body = shown(
      '<script>alert(1)</script>\n\n<img src=x onerror=alert(1)> [a](https://x.example) ![b](y.png)\n\n## Times'
    );
    expect(body).not.toMatch(/<script|<img|<h\d|href="https/);
    expect(body).toContain('&lt;script>alert(1)&lt;/script>');
    expect(body).toContain('[a](https://x.example)');
    expect(body).toContain('Times');
    expect(body).not.toContain('##');
  });

  it('shows an answer that is only half written', () => {
    expect(shown('**Monday [1')).toContain('**Monday [1');
  });
});
