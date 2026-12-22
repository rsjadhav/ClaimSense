import { test, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import App from './App';

test('renders claims workbench',()=>{render(<MemoryRouter><App/></MemoryRouter>);expect(screen.getByText('Claims queue')).toBeTruthy()});
