import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, test, expect } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import App from './App.modern';

afterEach(() => {
  localStorage.clear();
  cleanup();
});

test('requires login before showing the claims workbench', () => {
  render(<MemoryRouter><App/></MemoryRouter>);
  expect(screen.getByRole('heading', { name: 'Claims operations' })).toBeTruthy();
  expect(screen.getByLabelText('Username')).toBeTruthy();
  expect(screen.getByLabelText('Password')).toBeTruthy();
});
