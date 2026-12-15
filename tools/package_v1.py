"""Backward-compatible entry point for the current PM-Agent release."""
if __package__:
    from .package_release import FILES, NAME, build, main
else:
    from package_release import FILES, NAME, build, main

if __name__=='__main__':
    main()
