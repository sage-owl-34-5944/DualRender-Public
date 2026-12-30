from dualrender import storage
if __name__ == '__main__':
    storage.configure()
    from dualrender.lite import main
    main()
