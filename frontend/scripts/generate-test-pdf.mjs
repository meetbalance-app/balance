#!/usr/bin/env node

import { writeFile } from "node:fs/promises";
import { execFile } from "node:child_process";
import path from "node:path";
import { promisify } from "node:util";
import { chromium } from "@playwright/test";

const execFileAsync = promisify(execFile);

const configuredBaseUrl = process.env.PDF_TEST_BASE_URL?.trim() ?? "";
const fallbackBaseUrls = ["http://127.0.0.1:3000", "http://localhost:3000"];

const outputPath = path.resolve(process.cwd(), process.env.PDF_TEST_OUTPUT ?? "test-export.pdf");
const sessionToken = process.env.BALANCE_SESSION ?? "";
const timeoutMs = Number.parseInt(process.env.PDF_TEST_TIMEOUT_MS ?? "120000", 10);

function fail(message) {
  console.error(`PDF test export failed: ${message}`);
  process.exit(1);
}

function parseSessionToken(rawOutput) {
  const matchers = [
    /Cookie-waarde:\s*([^\s]+)/i,
    /Cookie\s*value:\s*([^\s]+)/i,
    /balance_session\s*[=:]\s*([^\s]+)/i,
  ];

  for (const matcher of matchers) {
    const match = rawOutput.match(matcher);
    if (match?.[1]) {
      return match[1].trim();
    }
  }

  return "";
}

async function issueSessionTokenAutomatically() {
  const backendDir = path.resolve(process.cwd(), "../backend");

  try {
    const { stdout, stderr } = await execFileAsync(
      "uv",
      ["run", "python", "-m", "scripts.issue_dev_session"],
      {
        cwd: backendDir,
        timeout: timeoutMs,
      },
    );

    const combined = `${stdout}\n${stderr}`;
    const token = parseSessionToken(combined);

    if (!token) {
      throw new Error("Could not parse balance_session token from issue_dev_session output");
    }

    return token;
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    throw new Error(
      `Automatic session bootstrap failed via backend/scripts.issue_dev_session. ${message}`,
      { cause: error },
    );
  }
}

async function isReachable(url) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 5000);
  try {
    const response = await fetch(`${url}/insights/builder`, {
      method: "GET",
      signal: controller.signal,
    });
    return response.status >= 200 && response.status < 500;
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
  }
}

async function resolveBaseUrl() {
  if (configuredBaseUrl) {
    return configuredBaseUrl.replace(/\/$/, "");
  }

  for (const candidate of fallbackBaseUrls) {
    if (await isReachable(candidate)) {
      return candidate;
    }
  }

  return fallbackBaseUrls[0];
}

async function findGenerateButton(page) {
  const candidates = [
    page.getByRole("button", { name: /generate report/i }),
    page.locator('button:has-text("Generate report")'),
  ];

  for (const candidate of candidates) {
    if ((await candidate.count()) > 0) {
      return candidate.first();
    }
  }

  return null;
}

async function run() {
  const baseUrl = await resolveBaseUrl();
  const reportUrl = `${baseUrl}/insights/builder`;

  let effectiveSessionToken = sessionToken.trim();
  if (!effectiveSessionToken) {
    console.log("No BALANCE_SESSION provided, creating a temporary dev session automatically...");
    effectiveSessionToken = await issueSessionTokenAutomatically();
  }

  const browser = await chromium.launch({
    headless: true,
    args: ["--no-sandbox", "--disable-setuid-sandbox"],
  });

  try {
    const context = await browser.newContext({
      viewport: { width: 1440, height: 1200 },
      deviceScaleFactor: 2,
    });

    if (effectiveSessionToken) {
      const target = new URL(baseUrl);
      await context.addCookies([
        {
          // Over https the backend reads only `__Host-balance_session` (host-only, Secure, Path=/).
          name: target.protocol === "https:" ? "__Host-balance_session" : "balance_session",
          value: effectiveSessionToken,
          domain: target.hostname,
          path: "/",
          sameSite: "Strict",
          secure: target.protocol === "https:",
          httpOnly: false,
        },
      ]);
    }

    const page = await context.newPage();
    await page.goto(reportUrl, { waitUntil: "networkidle", timeout: timeoutMs });

    const generateButton = await findGenerateButton(page);
    if (!generateButton) {
      fail(
        "Generate report button not found. Ensure the user session can access /insights/builder.",
      );
    }

    await generateButton.click({ force: true });
    await page.waitForSelector("#report-builder-print-target", {
      state: "attached",
      timeout: timeoutMs,
    });
    await page.waitForTimeout(2200);

    const payload = await page.evaluate(() => {
      const reportRoot = document.getElementById("report-builder-print-target");
      if (!reportRoot) {
        return null;
      }

      const stylesheetHrefs = Array.from(document.querySelectorAll('link[rel="stylesheet"]'))
        .map((link) => link.href)
        .filter((href) => href.length > 0);

      const inlineStyleBlocks = Array.from(document.querySelectorAll("style"))
        .map((styleTag) => styleTag.textContent ?? "")
        .filter((content) => content.trim().length > 0);

      return {
        reportHtml: reportRoot.outerHTML,
        stylesheetHrefs,
        inlineStyleBlocks,
        fileName: "test-export",
      };
    });

    if (!payload) {
      fail("Report preview container was not available after generation.");
    }

    const apiUrl = `${baseUrl}/api/reports/pdf`;
    const response = await page.request.post(apiUrl, {
      headers: { "Content-Type": "application/json" },
      data: payload,
      timeout: timeoutMs,
    });

    if (!response.ok()) {
      const detail = await response.text();
      fail(`PDF endpoint returned ${response.status()}: ${detail}`);
    }

    const bytes = await response.body();
    await writeFile(outputPath, bytes);

    console.log(`PDF generated: ${outputPath}`);
    console.log(`Source page: ${reportUrl}`);
    console.log(
      "Session mode: automatic" +
        (sessionToken.trim() ? " (from BALANCE_SESSION)" : " (issued via backend script)"),
    );
  } finally {
    await browser.close();
  }
}

run().catch((error) => {
  fail(error instanceof Error ? error.message : String(error));
});
