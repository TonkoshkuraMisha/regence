// --- FILE: frontend/src/components/settings/AccountNameField.tsx ---
// The account's name for the browser's password manager (task 41.21). A settings form that asks for the current password
// (e-mail change, password change, account deletion, kid mode, two-step sign-in) shows no username, so Chrome took the
// nearest field before the password - the new e-mail address - for the username and filled it with the saved name
// (the owner on the settings page, 06.12). Chromium's guidance ("Create amazing password forms", chromium.org): put a
// field with the username in every form that collects the password, hidden with CSS where the layout has no place for
// it. A field marked autocomplete="username" is the one the password manager fills and reads, so it leaves the others
// alone. The field has no name, so it is never part of what a form sends; the forms are submitted by their handlers.

/** A field the player never sees, holding the account's name for the password manager; nothing for a guest. */
export function AccountNameField({username}: {username: string | null}) {
    if (!username) return null;
    // defaultValue, not value: nobody edits the field, so it needs no state (a controlled one would need onChange); the
    // key renews it if the name it was given changes.
    return <input key={username} type="text" autoComplete="username" defaultValue={username} hidden
                  data-testid="account-name-field"/>;
}
