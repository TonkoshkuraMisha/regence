// Settings -> notifications on this device (task 24.2): hidden where push cannot work, a switch that turns push on and
// off where it can, a hint when the browser blocked notifications.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {beforeEach, describe, expect, it, vi} from 'vitest';
import {PushSection} from '../PushSection';
import * as push from '../../../services/push';

vi.mock('../../../services/push', () => ({
    pushState: vi.fn(), currentSubscription: vi.fn(), enablePush: vi.fn(), disablePush: vi.fn(), storeTemplates: vi.fn(),
}));

const mocked = vi.mocked(push);

beforeEach(() => {
    vi.clearAllMocks();
    mocked.currentSubscription.mockResolvedValue(null);
});

describe('PushSection', () => {
    it('is hidden where push cannot work', async () => {
        mocked.pushState.mockResolvedValue('off');
        const {container} = render(<PushSection sectionClass="" headingClass=""/>);
        await act(async () => undefined);
        expect(container).toBeEmptyDOMElement();
    });

    it('turns push on and off', async () => {
        mocked.pushState.mockResolvedValue('ready');
        mocked.enablePush.mockResolvedValue(true);
        render(<PushSection sectionClass="" headingClass=""/>);
        const toggle = await screen.findByTestId('settings-push-toggle');
        await act(async () => {
            fireEvent.click(toggle);
        });
        expect(mocked.enablePush).toHaveBeenCalled();
        expect(toggle).toBeChecked();
        await act(async () => {
            fireEvent.click(toggle);
        });
        expect(mocked.disablePush).toHaveBeenCalled();
        expect(toggle).not.toBeChecked();
    });

    it('refreshes the templates when push is already on, and hints when notifications are blocked', async () => {
        mocked.pushState.mockResolvedValue('ready');
        mocked.currentSubscription.mockResolvedValue({} as PushSubscription);
        render(<PushSection sectionClass="" headingClass=""/>);
        expect(await screen.findByTestId('settings-push-toggle')).toBeChecked();
        expect(mocked.storeTemplates).toHaveBeenCalled();
    });

    it('shows a hint when notifications are blocked', async () => {
        mocked.pushState.mockResolvedValue('denied');
        render(<PushSection sectionClass="" headingClass=""/>);
        expect(await screen.findByTestId('settings-push-denied')).toBeInTheDocument();
    });
});
