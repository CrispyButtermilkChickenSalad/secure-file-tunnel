# Layer

Layer is a private, single-user file library for moving files between computers. Create a project, add optional groups, then upload and download files. STL, OBJ and 3MF files can be previewed in the browser.

## Getting started

Follow the repository README to run the application locally or deploy the HTTPS server. The server stores your database and files; GitHub Pages alone cannot store or serve your private files.

## Using the library

**All files** shows everything, including files without a project. Upload there or in **No project** to leave files unassigned. Create a project with **+**, then choose **New group** within a project. Uploading in a project or group places files there.

Choose **Edit / move** to change a file's project or group, remove it from a project or group, and add comma-separated tags, a brand, and a status. Search filenames and metadata, or combine filters for tag, brand, status, group, and upload date. Date filters use the viewing device's local time zone. Use **Preview**, **Download**, or **Delete** on a file.

Back up the database and uploaded files before upgrading: existing databases are migrated automatically on server startup.

The preview supports STL, OBJ and 3MF files up to 30 MiB. It is not a printability check, and OBJ files do not load external materials or textures. Preview only trusted files.

## GitHub Pages

Publish the repository root from a branch, or use the included GitHub Actions Pages workflow. Configure `PAGES_ORIGIN` on your HTTPS server as described in the README, then enter that server's HTTPS address when signing in on the Pages site. The interface is public; files remain on your server. Only use a Pages origin controlled by an account you trust.

## Security and backups

Anyone with the shared password can access and delete all files. Enable HTTPS, choose a strong unique password, and keep the server and dependencies updated. Files are not encrypted at rest; use encrypted storage and backups. Back up both the server's `app_data` volume and its private `.env` file. See the README for limits and recovery details.
