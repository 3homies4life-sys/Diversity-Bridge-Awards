# Diversity Bridge Awards

**CM3130 – Interdisciplinary Team Project**  
Robert Gordon University | The Collective | 2026

## Project overview

We developed a website for Diversity Bridge SCIO to support the Cultural Exchange Festival and Awards Night in Aberdeen. The aim was to provide a welcoming website with an online nomination process and simple content management tools that organisers can use without editing code.

## Team members

| Name | Main contribution |
| --- | --- |
| Josh Turner | Website development, content editor and client demonstrations |
| Ruistan Fernandes | Requirements, technical support, testing, documentation and showcase poster |
| Adam Sim | Project planning, backlog and project records |
| Emilio Arquer | Website reviews, testing and user feedback |

## Website features

- Public pages for the festival, awards, partners and charity information.
- Online nominations and private nominee response links.
- Nomination database and role-based organiser and judge dashboards.
- Content editing for event details, awards, public wording and partner information.
- Email workflow with local email capture for testing.
- Festival and Awards Night ticketing settings for Luma.

## Technologies

- Python 3.12 or newer
- Django 5.2
- HTML, CSS and JavaScript
- SQLite for local development

## Running the website locally (Windows)

Clone the repository and open its folder in a terminal. Make sure Python 3.12 or newer is installed.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe launch_local.py
```

Open http://127.0.0.1:8000/ in your browser. Keep the launcher running while using the website. Alternatively, double-click `Start Local App.cmd` and select option 1 after installing the dependencies.

The launcher prepares the local database and starts the website and email worker. To create the first organiser account, stop the running launcher and select option 2 in `Start Local App.cmd`. No default organiser password is supplied.

## Testing

Run the automated tests using a separate test database:

```powershell
.\.venv\Scripts\python.exe manage.py test awards.tests -v 2
```

See the deployment guide for further verification and launch checks.

## Project links

- [Hosted demonstration](https://diversity-bridge-demo.onrender.com/)
- [Trello project board](https://trello.com/b/GAOfD9cu/diversity-bridge-awards-the-collective) (access required; retrospective project record)

## Documentation

- [Admin guide](ADMIN-GUIDE.md) – managing website content and staff access.
- [Deployment guide](DEPLOYMENT.md) – setup, testing and production requirements.
- [Recovery guide](RECOVERY-GUIDE.md) – recovery procedures and data protection.

## Project status

The repository contains the updated local version of the website uploaded after the university showcase on 4 December 2026. The hosted demonstration may show an earlier version. Local emails are captured rather than sent by default. Live email delivery, event booking, production configuration, remaining manual checks and client sign-off must be confirmed before launch.

Local databases, environment files and runtime data are excluded from this repository. Do not commit credentials or private nomination information.
