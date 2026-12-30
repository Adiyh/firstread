"""Writes the made-up broker submissions in samples/. Run: python -m scripts.make_samples"""
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

OUT = Path(__file__).parent.parent / "samples"
STYLES = getSampleStyleSheet()


def pdf(path, title, intro, rows, header=False):
    table = Table(rows, hAlign="LEFT", colWidths=None if header else [170, 330])
    style = [("GRID", (0, 0), (-1, -1), 0.5, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 9),
             ("VALIGN", (0, 0), (-1, -1), "TOP")]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey))
    table.setStyle(TableStyle(style))
    SimpleDocTemplate(str(path), pagesize=letter, title=title, invariant=1).build([
        Paragraph(title, STYLES["Title"]), Paragraph(intro, STYLES["Normal"]), Spacer(1, 14), table])


def schedule(path, rows, total):
    book = Workbook()
    sheet = book.active
    sheet.title = "Locations"
    sheet.append(["Address", "City", "State", "Use", "Construction", "Year built", "Sprinklers", "Insured value (USD)"])
    for row in rows:
        sheet.append(row)
    sheet.append(["Total", None, None, None, None, None, None, total])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for column, width in zip("ABCDEFGH", (24, 14, 8, 26, 24, 12, 12, 20)):
        sheet.column_dimensions[column].width = width
    book.save(path)


def application(folder, **answers):
    pdf(folder / "application.pdf", "Commercial Insurance Application",
        "Property and general liability. Completed by the broker.",
        [[k.replace("_", " ").capitalize(), v] for k, v in answers.items()])


def claims(folder, insured, period, rows):
    pdf(folder / "claims-history.pdf", "Claims History", f"Insured: {insured}. Period covered: {period}.",
        [["Date of loss", "Cause", "Amount paid", "Status"], *rows], header=True)


def email(folder, text):
    (folder / "email.txt").write_text(text.strip() + "\n", encoding="utf-8", newline="\n")


def main():
    folder = {}
    for ref in ("FR-1001", "FR-1002", "FR-1003", "FR-1004"):
        folder[ref] = OUT / ref
        folder[ref].mkdir(parents=True, exist_ok=True)

    # One year built is missing.
    f = folder["FR-1001"]
    email(f, """
From: Halden Brokerage
Subject: New submission: Delmar Print Works

Hello,

Please find attached our submission for Delmar Print Works, a commercial printer with
three locations in Ohio. Cover is needed from March 1, 2027.

We are still confirming some building details and will follow up.

Regards,
Halden Brokerage""")
    application(f, applicant="Delmar Print Works", business="Commercial printing of brochures and packaging",
                years_in_business="22", cover_requested="Property and general liability",
                proposed_start_date="March 1, 2027", total_insured_value="$18,400,000")
    schedule(f / "locations.xlsx", [
        ["410 Foundry Street", "Dayton", "OH", "Print plant", "Masonry non-combustible", 1994, "Yes", 7_200_000],
        ["88 Harbor Avenue", "Toledo", "OH", "Print plant", "Masonry non-combustible", 2001, "Yes", 6_100_000],
        ["1200 Summit Road", "Akron", "OH", "Paper warehouse", "Joisted masonry", None, "No", 5_100_000]], 18_400_000)
    claims(f, "Delmar Print Works", "January 2022 to December 2026",
           [["June 14, 2024", "Water damage, burst pipe at Toledo", "$84,500", "Closed"]])

    # Complete and consistent.
    f = folder["FR-1002"]
    email(f, """
From: Pike and Lowe
Subject: New business: Tolland Furniture

Hi team,

New business for you: Tolland Furniture makes upholstered chairs at two sites.
Application, schedule and claims history attached. Target start is February 15, 2027.

Thanks,
Pike and Lowe""")
    application(f, applicant="Tolland Furniture", business="Upholstered furniture manufacturing",
                years_in_business="31", cover_requested="Property and general liability",
                proposed_start_date="February 15, 2027", total_insured_value="$7,900,000")
    schedule(f / "locations.xlsx", [
        ["15 Mill Lane", "Hickory", "NC", "Furniture factory", "Masonry non-combustible", 1998, "Yes", 5_300_000],
        ["2 Depot Street", "Hickory", "NC", "Finished goods warehouse", "Non-combustible", 2009, "Yes", 2_600_000]], 7_900_000)
    claims(f, "Tolland Furniture", "January 2022 to December 2026",
           [["None reported", "No claims in the period", "$0", "-"]])

    # The application's total does not match the schedule.
    f = folder["FR-1003"]
    email(f, """
From: Carrow Partners
Subject: Fwd: Benning Hotels, property and GL

Forwarding the Benning Hotels account. Four hotels, cover from April 1, 2027.
The client is looking at several insurers, so an early answer would help.

Carrow Partners""")
    application(f, applicant="Benning Hotels", business="Hotel owner and operator",
                years_in_business="17", cover_requested="Property and general liability",
                proposed_start_date="April 1, 2027", total_insured_value="$62,500,000")
    schedule(f / "locations.xlsx", [
        ["900 Lakeshore Drive", "Madison", "WI", "Hotel, 140 rooms", "Fire resistive", 2006, "Yes", 21_000_000],
        ["45 Capitol Square", "Columbus", "OH", "Hotel, 120 rooms", "Fire resistive", 1999, "Yes", 18_500_000],
        ["300 River Walk", "Grand Rapids", "MI", "Hotel, 95 rooms", "Masonry non-combustible", 1987, "Yes", 14_000_000],
        ["12 Old Post Road", "Galena", "IL", "Historic inn, 40 rooms", "Frame", 1921, "No", 12_000_000]], 65_500_000)
    claims(f, "Benning Hotels", "January 2022 to December 2026",
           [["March 3, 2023", "Kitchen fire at Galena", "$212,000", "Closed"],
            ["August 19, 2025", "Guest slip and fall at Columbus", "$38,000", "Open"]])

    # No schedule and no claims history.
    f = folder["FR-1004"]
    email(f, """
From: Orchard Risk
Subject: Kessler Machine Shop, please quote

Please quote Kessler Machine Shop. They do precision metal machining from one building
in Fort Wayne, Indiana. Start date February 1, 2027. I will send the rest when I have it.

Orchard Risk""")
    application(f, applicant="Kessler Machine Shop", business="Precision metal machining",
                years_in_business="9", cover_requested="Property and general liability",
                proposed_start_date="February 1, 2027", total_insured_value="To follow")


if __name__ == "__main__":
    main()
