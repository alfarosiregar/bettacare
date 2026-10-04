import React from 'react';
import MarkdownText from '../MarkdownText';

describe('MarkdownText component', () => {
  it('dapat di-render tanpa crash untuk konten kosong', () => {
    const res = MarkdownText({ content: '' });
    expect(res).toBeNull();
  });

  it('dapat menerima teks markdown dengan bold **teks** dan merendernya', () => {
    const content = 'Ikan terindikasi **Busuk Sirip (Fin Rot)** dan perlu penanganan.';
    const element = MarkdownText({ content });
    expect(element).toBeDefined();
    expect(React.isValidElement(element)).toBe(true);
  });

  it('dapat mem-parse list poin butir', () => {
    const content = '- Poin pertama\n- Poin kedua';
    const element = MarkdownText({ content });
    expect(element).toBeDefined();
    expect(React.isValidElement(element)).toBe(true);
  });
});
