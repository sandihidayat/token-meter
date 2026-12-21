package app.tokenmeter

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL
import java.text.SimpleDateFormat
import java.util.Locale
import java.util.UUID
import kotlin.concurrent.thread

/**
 * Token Meter: shows Muse weekly usage and additional tokens.
 *
 * Bitwarden-style flow: first enter a relay server address, the app probes
 * /api/v1/info, then pair with a one-time code (or sign up, if the server
 * allows it). Multiple profiles (server + Muse account) are supported.
 * Opening the app only reads the last published snapshot; a fresh check
 * happens only when Refresh is tapped, which wakes the user's Muse agent
 * through the relay. No widget, no background service.
 */
class MainActivity : Activity() {

    data class Profile(
        val id: String,
        var name: String,
        val serverUrl: String,
        val tenantId: String,
        val token: String,
        var cachedUsage: String? = null
    )

    private lateinit var serverSection: LinearLayout
    private lateinit var pairSection: LinearLayout
    private lateinit var usageSection: LinearLayout
    private lateinit var profilesSection: LinearLayout
    private lateinit var serverInput: EditText
    private lateinit var recentServersLayout: LinearLayout
    private lateinit var pairServerText: TextView
    private lateinit var codeInput: EditText
    private lateinit var signupLayout: LinearLayout
    private lateinit var inviteInput: EditText
    private lateinit var nameInput: EditText
    private lateinit var emailInput: EditText
    private lateinit var profileText: TextView
    private lateinit var planText: TextView
    private lateinit var weeklyText: TextView
    private lateinit var weeklyBar: ProgressBar
    private lateinit var weeklyResetText: TextView
    private lateinit var additionalText: TextView
    private lateinit var additionalBar: ProgressBar
    private lateinit var updatedText: TextView
    private lateinit var statusText: TextView
    private lateinit var refreshButton: Button

    @Volatile private var busy = false
    private var pendingServerUrl: String? = null
    private var pendingServerName: String = ""
    private var pendingSignupMode: String = "closed"
    private var addingProfile = false

    private fun prefs() = getSharedPreferences("token_meter", Context.MODE_PRIVATE)
    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    // ------------------------------------------------------------ profiles

    private fun loadProfiles(): MutableList<Profile> {
        val raw = prefs().getString("profiles", null) ?: return mutableListOf()
        val list = mutableListOf<Profile>()
        try {
            val array = JSONArray(raw)
            for (i in 0 until array.length()) {
                val obj = array.getJSONObject(i)
                list.add(
                    Profile(
                        id = obj.getString("id"),
                        name = obj.optString("name", "Profile"),
                        serverUrl = obj.getString("server_url"),
                        tenantId = obj.optString("tenant_id", ""),
                        token = obj.getString("token"),
                        cachedUsage = obj.optString("cached_usage", "").ifEmpty { null }
                    )
                )
            }
        } catch (e: Exception) {
            // Corrupt profile store: start clean rather than crash.
        }
        return list
    }

    private fun saveProfiles(profiles: List<Profile>) {
        val array = JSONArray()
        for (profile in profiles) {
            array.put(
                JSONObject()
                    .put("id", profile.id)
                    .put("name", profile.name)
                    .put("server_url", profile.serverUrl)
                    .put("tenant_id", profile.tenantId)
                    .put("token", profile.token)
                    .put("cached_usage", profile.cachedUsage ?: "")
            )
        }
        prefs().edit().putString("profiles", array.toString()).apply()
    }

    private fun activeProfile(): Profile? {
        val profiles = loadProfiles()
        val activeId = prefs().getString("active_profile_id", null)
        return profiles.firstOrNull { it.id == activeId } ?: profiles.firstOrNull()
    }

    private fun setActive(profile: Profile) {
        prefs().edit().putString("active_profile_id", profile.id).apply()
    }

    private fun rememberServer(url: String) {
        val recent = prefs().getString("recent_servers", "")!!
            .split("\n").filter { it.isNotEmpty() && it != url }
        val updated = (listOf(url) + recent).take(5)
        prefs().edit().putString("recent_servers", updated.joinToString("\n")).apply()
    }

    // ------------------------------------------------------------ UI helpers

    private fun card(): LinearLayout {
        val layout = LinearLayout(this)
        layout.orientation = LinearLayout.VERTICAL
        layout.setPadding(dp(20), dp(18), dp(20), dp(18))
        layout.background = GradientDrawable().apply {
            cornerRadius = dp(16).toFloat()
            setColor(Color.parseColor("#1E1E1E"))
        }
        val params = LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        )
        params.bottomMargin = dp(16)
        layout.layoutParams = params
        return layout
    }

    private fun label(text: String, sizeSp: Float, color: String, bold: Boolean = false): TextView {
        val view = TextView(this)
        view.text = text
        view.textSize = sizeSp
        view.setTextColor(Color.parseColor(color))
        if (bold) view.typeface = Typeface.DEFAULT_BOLD
        return view
    }

    private fun input(hint: String, type: Int): EditText {
        val view = EditText(this)
        view.hint = hint
        view.setHintTextColor(Color.parseColor("#757575"))
        view.setTextColor(Color.WHITE)
        view.textSize = 17f
        view.inputType = type
        return view
    }

    private fun bar(): ProgressBar {
        val view = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal)
        view.max = 100
        view.progress = 0
        view.progressTintList = ColorStateList.valueOf(Color.parseColor("#2196F3"))
        view.progressBackgroundTintList = ColorStateList.valueOf(Color.parseColor("#3A3A3A"))
        val params = LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, dp(10)
        )
        params.topMargin = dp(10)
        params.bottomMargin = dp(10)
        view.layoutParams = params
        return view
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val root = LinearLayout(this)
        root.orientation = LinearLayout.VERTICAL
        root.setPadding(dp(20), dp(28), dp(20), dp(28))
        root.setBackgroundColor(Color.parseColor("#121212"))

        root.addView(label("Token Meter", 28f, "#FFFFFF", bold = true))
        val subtitle = label("Muse usage", 15f, "#9E9E9E")
        subtitle.setPadding(0, dp(2), 0, dp(20))
        root.addView(subtitle)

        // --- Server address (first screen) ---
        serverSection = card()
        serverSection.addView(label("Server address", 19f, "#FFFFFF", bold = true))
        val serverHint = label(
            "Enter your Token Meter relay address, e.g. meter.example.com " +
                "or https://192.168.1.10:8791. Ask whoever runs the server " +
                "if you don't have one.",
            14f, "#BDBDBD"
        )
        serverHint.setPadding(0, dp(6), 0, dp(12))
        serverSection.addView(serverHint)
        serverInput = input(
            "meter.example.com",
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
        )
        serverSection.addView(serverInput)
        val continueButton = Button(this)
        continueButton.text = "Continue"
        continueButton.setOnClickListener { probeServer() }
        serverSection.addView(continueButton)
        recentServersLayout = LinearLayout(this)
        recentServersLayout.orientation = LinearLayout.VERTICAL
        serverSection.addView(recentServersLayout)
        root.addView(serverSection)

        // --- Pair / sign up ---
        pairSection = card()
        pairServerText = label("", 19f, "#FFFFFF", bold = true)
        pairSection.addView(pairServerText)
        val pairHint = label(
            "Enter the one-time phone pairing code from your Muse agent " +
                "or the server operator. Codes expire after 2 hours.",
            14f, "#BDBDBD"
        )
        pairHint.setPadding(0, dp(6), 0, dp(12))
        pairSection.addView(pairHint)
        codeInput = input(
            "XXXX-XXXX",
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS
        )
        codeInput.textSize = 20f
        codeInput.gravity = Gravity.CENTER
        pairSection.addView(codeInput)
        val pairButton = Button(this)
        pairButton.text = "Pair"
        pairButton.setOnClickListener { pair(codeInput.text.toString().trim()) }
        pairSection.addView(pairButton)

        signupLayout = LinearLayout(this)
        signupLayout.orientation = LinearLayout.VERTICAL
        val signupTitle = label("No code? Create an account", 16f, "#FFFFFF", bold = true)
        signupTitle.setPadding(0, dp(18), 0, dp(6))
        signupLayout.addView(signupTitle)
        inviteInput = input(
            "Invite code (if required)",
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS
        )
        signupLayout.addView(inviteInput)
        nameInput = input("Display name", InputType.TYPE_CLASS_TEXT)
        signupLayout.addView(nameInput)
        emailInput = input(
            "Email (if required)",
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS
        )
        signupLayout.addView(emailInput)
        val signupButton = Button(this)
        signupButton.text = "Sign up"
        signupButton.setOnClickListener { signUp() }
        signupLayout.addView(signupButton)
        pairSection.addView(signupLayout)

        val changeServerButton = Button(this)
        changeServerButton.text = "Use a different server"
        changeServerButton.setOnClickListener {
            pendingServerUrl = null
            updateSections()
        }
        pairSection.addView(changeServerButton)
        root.addView(pairSection)

        // --- Usage ---
        usageSection = card()
        profileText = label("", 14f, "#90CAF9")
        usageSection.addView(profileText)
        planText = label("Free plan", 20f, "#FFFFFF", bold = true)
        usageSection.addView(planText)
        weeklyText = label("—", 16f, "#E0E0E0")
        usageSection.addView(weeklyText)
        weeklyBar = bar()
        usageSection.addView(weeklyBar)
        weeklyResetText = label("", 14f, "#9E9E9E")
        usageSection.addView(weeklyResetText)
        val additionalTitle = label("Additional tokens", 20f, "#FFFFFF", bold = true)
        additionalTitle.setPadding(0, dp(18), 0, 0)
        usageSection.addView(additionalTitle)
        additionalText = label("—", 16f, "#E0E0E0")
        usageSection.addView(additionalText)
        additionalBar = bar()
        usageSection.addView(additionalBar)
        usageSection.addView(label("Never expires", 14f, "#9E9E9E"))
        root.addView(usageSection)

        refreshButton = Button(this)
        refreshButton.text = "Refresh"
        refreshButton.textSize = 17f
        refreshButton.setOnClickListener { refresh() }
        root.addView(refreshButton)

        updatedText = label("", 14f, "#9E9E9E")
        updatedText.setPadding(0, dp(14), 0, 0)
        root.addView(updatedText)
        statusText = label("", 14f, "#90CAF9")
        statusText.setPadding(0, dp(4), 0, 0)
        root.addView(statusText)

        // --- Profiles ---
        profilesSection = card()
        profilesSection.addView(label("Profiles", 17f, "#FFFFFF", bold = true))
        root.addView(profilesSection)

        val scroll = ScrollView(this)
        scroll.setBackgroundColor(Color.parseColor("#121212"))
        scroll.addView(root)
        setContentView(scroll)

        updateSections()
        activeProfile()?.let { profile ->
            showCached(profile)
            loadUsage(profile)
        }
    }

    private fun updateSections() {
        val hasProfile = activeProfile() != null
        val showServer = addingProfile || !hasProfile
        serverSection.visibility =
            if (showServer && pendingServerUrl == null) View.VISIBLE else View.GONE
        pairSection.visibility =
            if (showServer && pendingServerUrl != null) View.VISIBLE else View.GONE
        usageSection.visibility = if (!showServer && hasProfile) View.VISIBLE else View.GONE
        refreshButton.visibility = usageSection.visibility
        profilesSection.visibility = if (hasProfile) View.VISIBLE else View.GONE
        if (serverSection.visibility == View.VISIBLE) renderRecentServers()
        if (profilesSection.visibility == View.VISIBLE) renderProfiles()
    }

    private fun renderRecentServers() {
        recentServersLayout.removeAllViews()
        val recent = prefs().getString("recent_servers", "")!!
            .split("\n").filter { it.isNotEmpty() }
        if (recent.isEmpty()) return
        val title = label("Recent servers", 14f, "#9E9E9E")
        title.setPadding(0, dp(14), 0, dp(4))
        recentServersLayout.addView(title)
        for (url in recent) {
            val button = Button(this)
            button.text = url
            button.setOnClickListener {
                serverInput.setText(url)
                probeServer()
            }
            recentServersLayout.addView(button)
        }
    }

    private fun renderProfiles() {
        while (profilesSection.childCount > 1) {
            profilesSection.removeViewAt(1)
        }
        val active = activeProfile()
        for (profile in loadProfiles()) {
            val row = LinearLayout(this)
            row.orientation = LinearLayout.HORIZONTAL
            val switchButton = Button(this)
            switchButton.text =
                (if (profile.id == active?.id) "● " else "○ ") +
                    "${profile.name} · ${profile.serverUrl.removePrefix("https://")}"
            switchButton.layoutParams = LinearLayout.LayoutParams(
                0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f
            )
            switchButton.setOnClickListener {
                setActive(profile)
                addingProfile = false
                pendingServerUrl = null
                updateSections()
                showCached(profile)
                loadUsage(profile)
            }
            row.addView(switchButton)
            val removeButton = Button(this)
            removeButton.text = "Remove"
            removeButton.setOnClickListener { confirmRemoveProfile(profile) }
            row.addView(removeButton)
            profilesSection.addView(row)
        }
        val addButton = Button(this)
        addButton.text = "Add profile"
        addButton.setOnClickListener {
            addingProfile = true
            pendingServerUrl = null
            serverInput.text.clear()
            updateSections()
            setStatus("Enter the server address for the new profile.")
        }
        profilesSection.addView(addButton)
        if (addingProfile) {
            val cancelButton = Button(this)
            cancelButton.text = "Cancel adding"
            cancelButton.setOnClickListener {
                addingProfile = false
                pendingServerUrl = null
                updateSections()
            }
            profilesSection.addView(cancelButton)
        }
    }

    private fun setStatus(text: String) {
        runOnUiThread { statusText.text = text }
    }

    // ------------------------------------------------------------ rendering

    private fun showCached(profile: Profile) {
        profileText.text = "${profile.name} · ${profile.serverUrl.removePrefix("https://")}"
        val cached = profile.cachedUsage ?: return
        try {
            renderUsage(JSONObject(cached))
        } catch (e: Exception) {
            // Ignore a corrupt cache; the next load replaces it.
        }
    }

    private fun renderUsage(root: JSONObject) {
        val usage = root.optJSONObject("usage") ?: return
        val plan = usage.optString("plan", "free")
        planText.text = plan.replaceFirstChar { it.uppercase() } + " plan"
        val weekly = usage.optInt("weekly_used_percent", 0)
        weeklyText.text = "$weekly% of weekly limit used"
        weeklyBar.progress = weekly.coerceIn(0, 100)
        val reset = usage.optString("weekly_reset_text", "")
        weeklyResetText.text = if (reset.isEmpty()) "" else "Weekly limit resets $reset"
        val additional = usage.optInt("additional_used_percent", 0)
        val remainingText = usage.optString("additional_remaining_text", "")
        additionalText.text =
            if (remainingText.isEmpty()) "$additional% used"
            else "$additional% used · $remainingText tokens left"
        additionalBar.progress = additional.coerceIn(0, 100)
        val updated = root.optString("updated_at", "")
        updatedText.text = if (updated.isEmpty()) "" else "Last updated ${formatUpdated(updated)}"
    }

    private fun formatUpdated(serverTime: String): String {
        return try {
            val parser = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ssZ", Locale.US)
            val date = parser.parse(serverTime) ?: return serverTime
            SimpleDateFormat("MMM d, HH:mm zzz", Locale.US).format(date)
        } catch (e: Exception) {
            serverTime
        }
    }

    // ------------------------------------------------------------ network

    /** Returns (httpCode, jsonBody). Throws on network failure. */
    private fun request(
        serverUrl: String,
        method: String,
        path: String,
        body: JSONObject?,
        token: String?
    ): Pair<Int, JSONObject> {
        val conn = URL(serverUrl + path).openConnection() as HttpURLConnection
        conn.requestMethod = method
        conn.connectTimeout = 15000
        conn.readTimeout = 15000
        conn.setRequestProperty("User-Agent", "TokenMeter/0.2.0")
        conn.setRequestProperty("Accept", "application/json")
        if (token != null) conn.setRequestProperty("Authorization", "Bearer $token")
        if (body != null) {
            conn.doOutput = true
            conn.setRequestProperty("Content-Type", "application/json")
            conn.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
        }
        val code = conn.responseCode
        val stream = if (code in 200..299) conn.inputStream else conn.errorStream
        val text = stream?.let {
            BufferedReader(InputStreamReader(it, Charsets.UTF_8)).use { reader -> reader.readText() }
        } ?: ""
        conn.disconnect()
        val json = try {
            if (text.isBlank()) JSONObject() else JSONObject(text)
        } catch (e: Exception) {
            JSONObject()
        }
        return Pair(code, json)
    }

    /** Normalize user input to scheme://host[:port]; null if unusable. */
    private fun normalizeServerUrl(raw: String): String? {
        var value = raw.trim().trimEnd('/')
        if (value.isEmpty()) return null
        if (!value.contains("://")) value = "https://$value"
        return try {
            val url = URL(value)
            if (url.protocol != "https" && url.protocol != "http") return null
            if (url.host.isNullOrEmpty()) return null
            val port = if (url.port != -1) ":${url.port}" else ""
            "${url.protocol}://${url.host}$port"
        } catch (e: Exception) {
            null
        }
    }

    private fun probeServer() {
        if (busy) return
        val url = normalizeServerUrl(serverInput.text.toString())
        if (url == null) {
            setStatus("That address doesn't look right. Example: meter.example.com")
            return
        }
        busy = true
        setStatus("Contacting $url …")
        thread {
            try {
                val (httpCode, json) = request(url, "GET", "/api/v1/info", null, null)
                if (httpCode == 200 && json.optString("service") == "token-meter") {
                    pendingServerUrl = url
                    pendingServerName = json.optString("server_name", "Token Meter")
                    pendingSignupMode = json.optString("signup_mode", "closed")
                    rememberServer(url)
                    runOnUiThread {
                        pairServerText.text = pendingServerName
                        signupLayout.visibility =
                            if (pendingSignupMode == "closed") View.GONE else View.VISIBLE
                        inviteInput.visibility =
                            if (pendingSignupMode == "invite") View.VISIBLE else View.GONE
                        updateSections()
                    }
                    val warning = if (url.startsWith("http://"))
                        " Warning: plain HTTP, only use this on a trusted network." else ""
                    setStatus("Connected to $pendingServerName " +
                        "(signup: $pendingSignupMode).$warning")
                } else {
                    setStatus("That server didn't answer as a Token Meter relay " +
                        "(HTTP $httpCode). Check the address and port.")
                }
            } catch (e: Exception) {
                setStatus("Could not reach $url: ${e.message}")
            } finally {
                busy = false
            }
        }
    }

    private fun pair(code: String) {
        if (busy) return
        val serverUrl = pendingServerUrl ?: return
        if (code.isEmpty()) {
            setStatus("Enter the pairing code first.")
            return
        }
        busy = true
        setStatus("Pairing…")
        thread {
            try {
                val (httpCode, json) = request(
                    serverUrl, "POST", "/api/v1/pair",
                    JSONObject().put("code", code).put("device_label", "android"),
                    null
                )
                when {
                    httpCode == 200 && json.optString("role") == "phone" -> {
                        val profile = Profile(
                            id = UUID.randomUUID().toString(),
                            name = pendingServerName.ifEmpty { "Profile" },
                            serverUrl = serverUrl,
                            tenantId = json.optString("tenant_id", ""),
                            token = json.getString("token")
                        )
                        val profiles = loadProfiles()
                        profiles.add(profile)
                        saveProfiles(profiles)
                        setActive(profile)
                        addingProfile = false
                        pendingServerUrl = null
                        runOnUiThread {
                            codeInput.text.clear()
                            updateSections()
                            showCached(profile)
                        }
                        setStatus("Paired. Tap Refresh for a fresh check.")
                        loadUsage(profile)
                    }
                    httpCode == 200 ->
                        setStatus("That was an agent pairing code. " +
                            "Enter the phone pairing code instead.")
                    else -> {
                        val error = json.optString("error", "pairing failed")
                        setStatus(
                            when (error) {
                                "invalid_pairing_code" ->
                                    "Invalid or already-used code. Ask for a new one."
                                "pairing_code_expired" ->
                                    "That code expired. Ask for a new one."
                                else -> "Pairing failed ($error)."
                            }
                        )
                    }
                }
            } catch (e: Exception) {
                setStatus("Network error: ${e.message}")
            } finally {
                busy = false
            }
        }
    }

    private fun signUp() {
        if (busy) return
        val serverUrl = pendingServerUrl ?: return
        busy = true
        setStatus("Creating account…")
        thread {
            try {
                val body = JSONObject()
                    .put("display_name", nameInput.text.toString().trim())
                    .put("email", emailInput.text.toString().trim())
                val invite = inviteInput.text.toString().trim()
                if (invite.isNotEmpty()) body.put("invite_code", invite)
                val (httpCode, json) = request(
                    serverUrl, "POST", "/api/v1/signup", body, null
                )
                if (httpCode == 201) {
                    val agentCode = json.optString("agent_pairing_code", "")
                    val phoneCode = json.optString("phone_pairing_code", "")
                    busy = false
                    runOnUiThread {
                        AlertDialog.Builder(this)
                            .setTitle("Account created")
                            .setMessage(
                                "Give this agent pairing code to your Muse " +
                                    "agent so it can publish your usage:\n\n" +
                                    "$agentCode\n\nIt expires in 2 hours. " +
                                    "This phone will pair itself now."
                            )
                            .setPositiveButton("Pair this phone") { _, _ -> pair(phoneCode) }
                            .setCancelable(false)
                            .show()
                    }
                } else {
                    val error = json.optString("error", "signup failed")
                    setStatus(
                        when (error) {
                            "invalid_invite_code" -> "Invalid invite code."
                            "invite_code_expired" -> "That invite code expired."
                            "invite_code_exhausted" -> "That invite code was already used up."
                            "email_domain_not_allowed" ->
                                "This server only accepts signups from its company email domain."
                            "signup_closed" -> "This server does not allow signups."
                            else -> "Signup failed ($error)."
                        }
                    )
                }
            } catch (e: Exception) {
                setStatus("Network error: ${e.message}")
            } finally {
                busy = false
            }
        }
    }

    /** Read the last published snapshot only; never triggers a fresh check. */
    private fun loadUsage(profile: Profile) {
        thread {
            try {
                val (httpCode, json) = request(
                    profile.serverUrl, "GET", "/api/v1/usage", null, profile.token
                )
                when {
                    httpCode == 200 -> {
                        cacheUsage(profile, json)
                        if (activeProfile()?.id == profile.id) {
                            runOnUiThread {
                                profileText.text = "${profile.name} · " +
                                    profile.serverUrl.removePrefix("https://")
                                renderUsage(json)
                            }
                            if (json.optBoolean("pending", false)) {
                                setStatus("A refresh is already in progress…")
                                pollUntilDone(profile, null)
                            }
                        }
                    }
                    httpCode == 401 -> handleUnauthorized(profile)
                    else -> setStatus("Could not load usage (HTTP $httpCode).")
                }
            } catch (e: Exception) {
                setStatus("Offline or server unreachable. Showing last known values.")
            }
        }
    }

    private fun cacheUsage(profile: Profile, json: JSONObject) {
        val profiles = loadProfiles()
        profiles.firstOrNull { it.id == profile.id }?.cachedUsage = json.toString()
        saveProfiles(profiles)
    }

    private fun refresh() {
        if (busy) return
        val profile = activeProfile() ?: return
        busy = true
        runOnUiThread {
            refreshButton.isEnabled = false
            window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
        setStatus("Requesting refresh…")
        thread {
            try {
                val (httpCode, json) = request(
                    profile.serverUrl, "POST", "/api/v1/refresh",
                    JSONObject(), profile.token
                )
                when (httpCode) {
                    202 -> {
                        val requestId = json.optString("request_id", "")
                        setStatus("Waiting for your Muse agent…")
                        pollUntilDone(profile, requestId.ifEmpty { null })
                    }
                    429 -> {
                        val retry = json.optInt("retry_after_seconds", 60)
                        setStatus("Just refreshed. Try again in ${retry}s.")
                        loadUsage(profile)
                    }
                    401 -> handleUnauthorized(profile)
                    else -> setStatus("Refresh failed (HTTP $httpCode).")
                }
            } catch (e: Exception) {
                setStatus("Network error: ${e.message}")
            } finally {
                busy = false
                runOnUiThread {
                    refreshButton.isEnabled = true
                    window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                }
            }
        }
    }

    /** Poll /usage until the refresh completes or ~3 minutes pass. */
    private fun pollUntilDone(profile: Profile, requestId: String?) {
        val started = System.currentTimeMillis()
        while (System.currentTimeMillis() - started < 180_000) {
            Thread.sleep(3000)
            try {
                val (httpCode, json) = request(
                    profile.serverUrl, "GET", "/api/v1/usage", null, profile.token
                )
                if (httpCode == 401) {
                    handleUnauthorized(profile)
                    return
                }
                if (httpCode != 200) continue
                cacheUsage(profile, json)
                if (activeProfile()?.id == profile.id) {
                    runOnUiThread { renderUsage(json) }
                }
                val pending = json.optBoolean("pending", false)
                val completedId = json.optString("completed_request_id", "")
                if (!pending && (requestId == null || completedId == requestId)) {
                    setStatus("Updated.")
                    return
                }
                val waited = (System.currentTimeMillis() - started) / 1000
                setStatus("Waiting for your Muse agent… ${waited}s")
            } catch (e: Exception) {
                // Keep polling; a transient network error is not fatal.
            }
        }
        setStatus("Still waiting after 3 minutes. Values shown may be stale; tap Refresh later.")
    }

    private fun handleUnauthorized(profile: Profile) {
        setStatus("Pairing for ${profile.name} is no longer valid. " +
            "Remove the profile and pair again with a new code.")
    }

    private fun confirmRemoveProfile(profile: Profile) {
        AlertDialog.Builder(this)
            .setTitle("Remove profile?")
            .setMessage(
                "This phone will forget the token for ${profile.name} " +
                    "(${profile.serverUrl}) and revoke it on the server. " +
                    "You will need a new pairing code to add it again."
            )
            .setPositiveButton("Remove") { _, _ ->
                thread {
                    try {
                        request(
                            profile.serverUrl, "DELETE", "/api/v1/tokens/self",
                            null, profile.token
                        )
                    } catch (e: Exception) {
                        // Best effort: local removal proceeds regardless.
                    }
                }
                val profiles = loadProfiles()
                profiles.removeAll { it.id == profile.id }
                saveProfiles(profiles)
                if (activeProfile() == null) {
                    addingProfile = false
                    pendingServerUrl = null
                } else {
                    setActive(activeProfile()!!)
                }
                updateSections()
                activeProfile()?.let {
                    showCached(it)
                    loadUsage(it)
                }
                setStatus("Profile removed.")
            }
            .setNegativeButton("Cancel", null)
            .show()
    }
}
