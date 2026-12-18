// The bot step of the New game window (task 48.13, step 15): its tabs, the guest without the ladder, and the panel of the
// chosen tab; the tab itself is held by the caller (the window mounts the step only while it is shown).
import {fireEvent, render, screen} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {BotsChooser} from '../BotsChooser';

const slots = {historical: <p>masters</p>, workshop: <p>workshop</p>, ladder: <p>ladder</p>};

describe('BotsChooser', () => {
    it('a player gets three tabs, the chosen one pressed, and its panel', () => {
        const onViewChange = vi.fn();
        render(<BotsChooser view="workshop" onViewChange={onViewChange} guest={false} {...slots}/>);
        const tabs = screen.getAllByRole('tab');
        expect(tabs.map((tab) => tab.textContent)).toEqual(['Historical', 'Workshop', 'Ladder']);
        expect(tabs.map((tab) => tab.getAttribute('aria-selected'))).toEqual(['false', 'true', 'false']);
        expect(screen.getByText('workshop')).toBeInTheDocument();
        expect(screen.queryByText('masters')).not.toBeInTheDocument();
        fireEvent.click(tabs[2]);
        expect(onViewChange).toHaveBeenCalledWith('ladder');
    });

    it('a guest has no ladder tab', () => {
        render(<BotsChooser view="historical" onViewChange={vi.fn()} guest {...slots}/>);
        expect(screen.getAllByRole('tab')).toHaveLength(2);
        expect(screen.getByText('masters')).toBeInTheDocument();
    });

    it('a session that ended on the ladder tab shows the masters with their tab pressed, not an empty panel (task 39.94)', () => {
        render(<BotsChooser view="ladder" onViewChange={vi.fn()} guest {...slots}/>);
        expect(screen.getAllByRole('tab').map((tab) => tab.getAttribute('aria-selected'))).toEqual(['true', 'false']);
        expect(screen.getByText('masters')).toBeInTheDocument();
        expect(screen.queryByText('ladder')).not.toBeInTheDocument();
    });
});
