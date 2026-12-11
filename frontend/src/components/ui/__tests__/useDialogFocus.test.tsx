// --- FILE: frontend/src/components/ui/__tests__/useDialogFocus.test.tsx ---
// Dialog focus (task 48.8): opening a dialog moves focus inside, Tab and Shift+Tab never leave it, closing it gives focus
// back to the button that opened it; a non-modal panel (trap: false) lets Tab out. Checked on the hook and on the shared
// Modal the way a keyboard user meets them.

import {render, screen} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {useRef, useState} from 'react';
import {describe, expect, it} from 'vitest';
import {Modal} from '../Modal';
import {useDialogFocus} from '../useDialogFocus';

function Harness({trap = true}: { trap?: boolean }) {
    const [open, setOpen] = useState(false);
    const dialog = useRef<HTMLDivElement>(null);
    useDialogFocus(dialog, open, {trap});
    return (
        <div>
            <button type="button" onClick={() => setOpen(true)}>open</button>
            <button type="button">page after</button>
            {open && (
                <div ref={dialog} role="dialog" aria-label="test dialog">
                    <button type="button">first</button>
                    <input aria-label="middle"/>
                    <button type="button" onClick={() => setOpen(false)}>last</button>
                </div>
            )}
        </div>
    );
}

describe('useDialogFocus', () => {
    it('opening moves focus to the first control of the dialog', async () => {
        const user = userEvent.setup();
        render(<Harness/>);
        await user.click(screen.getByText('open'));
        expect(screen.getByText('first')).toHaveFocus();
    });

    it('Tab goes round inside, Shift+Tab too - the page underneath is never reached', async () => {
        const user = userEvent.setup();
        render(<Harness/>);
        await user.click(screen.getByText('open'));
        await user.tab();
        expect(screen.getByLabelText('middle')).toHaveFocus();
        await user.tab();
        expect(screen.getByText('last')).toHaveFocus();
        await user.tab();
        expect(screen.getByText('first')).toHaveFocus();          // round, not out to "page after"
        await user.tab({shift: true});
        expect(screen.getByText('last')).toHaveFocus();           // and back round the other way
    });

    it('closing gives focus back to the button that opened the dialog', async () => {
        const user = userEvent.setup();
        render(<Harness/>);
        await user.click(screen.getByText('open'));
        await user.click(screen.getByText('last'));               // closes it
        expect(screen.queryByRole('dialog')).toBeNull();
        expect(screen.getByText('open')).toHaveFocus();
    });

    it('a non-modal panel lets Tab leave it', async () => {
        const user = userEvent.setup();
        render(<Harness trap={false}/>);
        await user.click(screen.getByText('open'));
        await user.tab();
        await user.tab();
        await user.tab();
        expect(screen.getByRole('dialog')).not.toContainElement(document.activeElement as HTMLElement);
    });
});

function AutoFocusHarness() {
    const [open, setOpen] = useState(false);
    const dialog = useRef<HTMLDivElement>(null);
    useDialogFocus(dialog, open);
    return (
        <div>
            <button type="button" onClick={() => setOpen(true)}>report</button>
            {open && (
                <div ref={dialog} role="dialog" aria-label="report dialog">
                    <textarea aria-label="what happened" autoFocus/>
                    <button type="button" onClick={() => setOpen(false)}>send</button>
                </div>
            )}
        </div>
    );
}

function NestedHarness() {
    const [outer, setOuter] = useState(false);
    const [inner, setInner] = useState(false);
    const outerRef = useRef<HTMLDivElement>(null);
    const innerRef = useRef<HTMLDivElement>(null);
    useDialogFocus(outerRef, outer);
    useDialogFocus(innerRef, inner);
    return (
        <div>
            <button type="button" onClick={() => setOuter(true)}>settings</button>
            {outer && (
                <div ref={outerRef} role="dialog" aria-label="outer">
                    <button type="button" onClick={() => setInner(true)}>confirm step</button>
                    <button type="button">outer other</button>
                </div>
            )}
            {inner && (
                <div ref={innerRef} role="dialog" aria-label="inner">
                    <button type="button" onClick={() => setInner(false)}>yes</button>
                    <button type="button">no</button>
                </div>
            )}
        </div>
    );
}

describe('useDialogFocus: review of #882', () => {
    it('an autoFocus field keeps its focus, and closing still returns focus to the opener', async () => {
        const user = userEvent.setup();
        render(<AutoFocusHarness/>);
        await user.click(screen.getByText('report'));
        expect(screen.getByLabelText('what happened')).toHaveFocus();
        await user.click(screen.getByText('send'));
        expect(screen.getByText('report')).toHaveFocus();
    });

    it('a dialog opened from another one keeps Tab, and closing it returns focus into the first one', async () => {
        const user = userEvent.setup();
        render(<NestedHarness/>);
        await user.click(screen.getByText('settings'));
        await user.click(screen.getByText('confirm step'));
        expect(screen.getByText('yes')).toHaveFocus();
        await user.tab();
        expect(screen.getByText('no')).toHaveFocus();
        await user.tab();
        expect(screen.getByText('yes')).toHaveFocus();            // the inner dialog keeps Tab, the outer does not steal it
        await user.click(screen.getByText('yes'));                // closes the inner one
        expect(screen.getByText('confirm step')).toHaveFocus();
    });
});

function ModalHarness() {
    const [open, setOpen] = useState(false);
    return (
        <div>
            <button type="button" onClick={() => setOpen(true)}>new game</button>
            <Modal open={open} onClose={() => setOpen(false)} title="New game" testId="modal">
                <button type="button">play</button>
            </Modal>
        </div>
    );
}

describe('Modal keeps the keyboard inside', () => {
    it('Tab cycles between the close cross and the content; Escape closes and focus returns', async () => {
        const user = userEvent.setup();
        render(<ModalHarness/>);
        await user.click(screen.getByText('new game'));
        expect(screen.getByTestId('modal-close')).toHaveFocus();
        await user.tab();
        expect(screen.getByText('play')).toHaveFocus();
        await user.tab();
        expect(screen.getByTestId('modal-close')).toHaveFocus();
        await user.keyboard('{Escape}');
        expect(screen.queryByTestId('modal')).toBeNull();
        expect(screen.getByText('new game')).toHaveFocus();
    });
});
