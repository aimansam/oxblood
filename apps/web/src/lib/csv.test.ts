import { expect, it } from 'vitest';
import { csvName, csvText } from './csv';

it('quotes what needs it, keeps numbers as numbers and defuses formulas', () => {
  expect(csvText(['a', 'b'], [['x, "y"', -5], ['=1+1', null], ['-5', undefined]])).toBe('a,b\n"x, ""y""",-5\n\'=1+1,\n\'-5,');
});

it('names the file after the exercise', () => {
  expect(csvName('results', ' National Cup: 2026! ')).toBe('results-national-cup-2026.csv');
  expect(csvName('results', '???')).toBe('results-exercise.csv');
});
