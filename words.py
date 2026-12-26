"""English and Hindi words for the interface and the reports. No AI is involved.

The English text is the key. {gaps} are filled in with numbers, names or website text.

t(text, lang, **values)   for text we are about to show, with its gaps still open
translate(text, lang)     for finished English text, such as the steps of a saved test
"""
import re
from functools import lru_cache

LANGUAGES = {"en": "English", "hi": "हिंदी"}

# In sentences made by the checks, the name of a gap says what may be in it:
#   n, n2, m        a number                 text, text2   website text inside “ ”
#   role            a kind of item           any, any2     anything, left as it is
#   item, item2     something that is itself translated
# [s] marks an ending that may be missing, so one line covers "1 press" and "2 presses".
HINDI = {
    # ---- The page ----
    "Open Door: can a blind person use your website?": "Open Door: क्या कोई नेत्रहीन व्यक्ति आपकी वेबसाइट इस्तेमाल कर सकता है?",
    "Language": "भाषा",
    "Can a blind person use your website? Let an AI find out.":
        "क्या कोई नेत्रहीन व्यक्ति आपकी वेबसाइट इस्तेमाल कर सकता है? AI से पता लगाइए।",
    "Like a crash-test dummy for websites: an AI uses the page the way a blind person does, using only the keyboard and what a screen reader says, and shows where they’d get stuck. You can also check the page for people who only use a keyboard, and for people with low vision.":
        "जैसे गाड़ियों की जाँच पुतले से होती है, वैसे ही यहाँ वेबसाइट की जाँच होती है: AI पेज को एक नेत्रहीन व्यक्ति की तरह, सिर्फ़ कीबोर्ड और स्क्रीन रीडर की आवाज़ के सहारे चलाता है और दिखाता है कि वे कहाँ अटकेंगे। आप पेज को सिर्फ़ कीबोर्ड इस्तेमाल करने वालों और कम दृष्टि वाले लोगों के लिए भी जाँच सकते हैं।",
    "Step 1": "चरण 1",
    "Step 2": "चरण 2",
    "Choose a website": "वेबसाइट चुनें",
    "Try our example": "हमारा उदाहरण आज़माएँ",
    "A blanket charity’s page with hidden problems": "कंबल बाँटने वाली संस्था का पेज, जिसमें समस्याएँ छिपी हैं",
    "Try the fixed example": "सुधारा हुआ उदाहरण आज़माएँ",
    "The same page after the problems are repaired": "समस्याएँ ठीक करने के बाद वही पेज",
    "Or paste a link to any public website": "या किसी भी सार्वजनिक वेबसाइट का लिंक पेस्ट करें",
    "Paste your page’s HTML": "अपने पेज का HTML पेस्ट करें",
    "For a page that isn’t online yet, or a site that blocks testing": "ऐसे पेज के लिए जो अभी ऑनलाइन नहीं है, या ऐसी साइट के लिए जो जाँच रोकती है",
    "Your page’s HTML, up to {n} KB": "आपके पेज का HTML, ज़्यादा से ज़्यादा {n} KB",
    "Open your page, press Ctrl+U to see its code, then copy all of it. Styles and pictures load only from full links that start with https://. Nothing is saved unless you tick “Save this test”. The screen reader test sends what it hears to Google Gemini, so leave out anything private.":
        "अपना पेज खोलें, उसका कोड देखने के लिए Ctrl+U दबाएँ, फिर पूरा कोड कॉपी करें। स्टाइल और तस्वीरें सिर्फ़ https:// से शुरू होने वाले पूरे लिंक से लोड होती हैं। जब तक आप “यह जाँच सहेजें” पर निशान नहीं लगाते, कुछ भी सहेजा नहीं जाता। स्क्रीन रीडर वाली जाँच जो सुनती है वह Google Gemini को भेजती है, इसलिए कोई निजी जानकारी न डालें।",
    "Choose who is visiting": "चुनें कि पेज पर कौन आ रहा है",
    "Test the page for someone who uses": "पेज को इनके लिए जाँचें जो इस्तेमाल करते हैं",
    "A screen reader": "स्क्रीन रीडर",
    "An AI uses the page the way a blind person does.": "AI पेज को एक नेत्रहीन व्यक्ति की तरह चलाता है।",
    "Only a keyboard": "सिर्फ़ कीबोर्ड",
    "Code presses Tab through the page. No AI.": "कोड पूरे पेज पर Tab दबाता है। AI नहीं।",
    "Zoomed-in text, for low vision": "बड़ा किया हुआ टेक्स्ट, कम दृष्टि के लिए",
    "Code checks contrast, zoom and small screens. No AI.": "कोड कंट्रास्ट, ज़ूम और छोटी स्क्रीन जाँचता है। AI नहीं।",
    "What should the AI try to do?": "AI को क्या करने की कोशिश करनी चाहिए?",
    "Request 2 blankets": "2 कंबल माँगना",
    "For Asha, delivered to the Sector 12 bus stop.": "आशा के लिए, सेक्टर 12 के बस स्टॉप पर पहुँचाने हैं।",
    "Find how to donate": "दान करने का तरीका ढूँढना",
    "Find the contact page": "संपर्क पेज ढूँढना",
    "Find how to ask for help": "मदद माँगने का तरीका ढूँढना",
    "Something else": "कुछ और",
    "Type your own task": "अपना काम लिखें",
    "Save this test": "यह जाँच सहेजें",
    "You get a link to replay and share it. Anyone with the link can see it, and it is deleted after {n} days.":
        "आपको इसे दोबारा देखने और साझा करने का लिंक मिलेगा। जिसके पास लिंक होगा वह इसे देख सकेगा, और {n} दिन बाद यह मिटा दी जाएगी।",
    "Warning: anyone with the link will be able to see your pasted page. Don’t save it if anything on it is private.":
        "चेतावनी: जिसके पास लिंक होगा वह आपका पेस्ट किया हुआ पेज देख सकेगा। अगर उसमें कुछ भी निजी है तो उसे न सहेजें।",
    "Start the test": "जाँच शुरू करें",
    "Watch a recorded test": "रिकॉर्ड की हुई जाँच देखें",
    "See a finished test played back, for any of the three visitors. No AI is running.":
        "तीनों में से किसी भी विज़िटर की पूरी हो चुकी जाँच दोबारा देखें। इसमें कोई AI नहीं चल रहा।",
    "No recorded tests have been chosen yet.": "अभी कोई रिकॉर्ड की हुई जाँच नहीं चुनी गई है।",
    "Broken example": "समस्याओं वाला उदाहरण",
    "Fixed example": "सुधारा हुआ उदाहरण",
    "Screen reader": "स्क्रीन रीडर",
    "Keyboard only": "सिर्फ़ कीबोर्ड",
    "Low vision": "कम दृष्टि",
    "Stop test": "जाँच रोकें",
    "Pause": "ठहरें",
    "Play": "चलाएँ",
    "Skip to results": "सीधे नतीजे देखें",
    "Play it back": "दोबारा चलाएँ",
    "What you see": "जो आप देखते हैं",
    "Listen": "सुनें",
    "Stop listening": "सुनना बंद करें",
    "Ask about this report": "इस रिपोर्ट के बारे में पूछें",
    "Ask": "पूछें",
    "about this report": "इस रिपोर्ट के बारे में",
    "Download as PDF": "PDF डाउनलोड करें",
    "Close": "बंद करें",
    "An AI answers using only this report, in plain words. It can be wrong, so check anything important.":
        "AI सिर्फ़ इस रिपोर्ट के आधार पर आसान शब्दों में जवाब देता है। वह ग़लत हो सकता है, इसलिए ज़रूरी बातें ख़ुद जाँच लें।",
    "Quick questions": "झटपट सवाल",
    "Your questions and the answers": "आपके सवाल और उनके जवाब",
    "Your question": "आपका सवाल",
    "How it works": "यह कैसे काम करता है",
    "The AI can’t see the page. It can only type and press keys such as Tab and Enter, and after each one it is told what a screen reader would say. You watch it try to finish the task.":
        "AI पेज को देख नहीं सकता। वह सिर्फ़ टाइप कर सकता है और Tab या Enter जैसी कुंजियाँ दबा सकता है, और हर बार उसे बताया जाता है कि स्क्रीन रीडर क्या बोलेगा। आप उसे काम पूरा करने की कोशिश करते देखते हैं।",
    "Code presses Tab through the page, takes a picture at every step, and checks that everything clickable can be reached, can be seen, never traps the keyboard and comes in a sensible order.":
        "कोड पूरे पेज पर Tab दबाता है, हर कदम पर तस्वीर लेता है, और जाँचता है कि क्लिक होने वाली हर चीज़ तक पहुँचा जा सके, वह दिखाई दे, कीबोर्ड कहीं फँसे नहीं और क्रम सही हो।",
    "Code views the page at 200% zoom and 320 pixels wide, and checks that text is dark enough to read, nothing scrolls sideways, and no words are cut off or overlapping.":
        "कोड पेज को 200% ज़ूम और 320 पिक्सेल चौड़ाई पर देखता है, और जाँचता है कि टेक्स्ट पढ़ने लायक गहरा हो, कुछ भी बाएँ-दाएँ न खिसके, और कोई शब्द कटा हुआ या एक-दूसरे पर चढ़ा हुआ न हो।",
    "For every visitor, a separate code check, with no AI guessing, lists the problems and shows how to repair them.":
        "हर विज़िटर के लिए एक अलग कोड जाँच, AI के अंदाज़े के बिना, समस्याएँ गिनाती है और उन्हें ठीक करने का तरीका बताती है।",
    "On real websites and pasted pages, Open Door never sends a form. It’s a quick first check, and testing with blind people is still the best way to be sure.":
        "असली वेबसाइटों और पेस्ट किए हुए पेजों पर Open Door कभी कोई फ़ॉर्म नहीं भेजता। यह एक झटपट पहली जाँच है। पक्का करने का सबसे अच्छा तरीका अब भी नेत्रहीन लोगों के साथ जाँच करना है।",
    "Built with Strands Agents (an AWS open-source project) and hosted on Amazon EC2. Uses Google Gemini, Playwright and Flask. The blanket charity is made up.":
        "Strands Agents (AWS का ओपन-सोर्स प्रोजेक्ट) से बना और Amazon EC2 पर चलता है। Google Gemini, Playwright और Flask का इस्तेमाल करता है। कंबल वाली संस्था काल्पनिक है।",

    # ---- Saved tests ----
    "Saved test": "सहेजी हुई जाँच",
    "Open Door report": "Open Door रिपोर्ट",
    "This is a test that someone saved. You can play it back, and the results are below.":
        "यह किसी की सहेजी हुई जाँच है। आप इसे दोबारा चला सकते हैं, और नतीजे नीचे हैं।",
    "Test a website yourself": "ख़ुद कोई वेबसाइट जाँचें",
    "This report isn’t here": "यह रिपोर्ट यहाँ नहीं है",
    "It may have been deleted by the person who saved it, or it is more than {n} days old. Check that you have the whole link.":
        "हो सकता है इसे सहेजने वाले ने मिटा दिया हो, या यह {n} दिन से पुरानी हो। देख लें कि आपके पास पूरा लिंक है।",
    "Anyone with this link can see the test. It will be deleted on {date}.":
        "जिसके पास यह लिंक है वह जाँच देख सकता है। यह {date} को मिटा दी जाएगी।",
    "Copy link": "लिंक कॉपी करें",
    "Download video": "वीडियो डाउनलोड करें",
    "Download accessible replay": "सुलभ रीप्ले डाउनलोड करें",
    "Delete": "मिटाएँ",
    "Link copied.": "लिंक कॉपी हो गया।",
    "Couldn’t copy the link. Select it above and copy it yourself.": "लिंक कॉपी नहीं हो सका। ऊपर लिखा लिंक चुनकर ख़ुद कॉपी करें।",
    "Making the video. This can take a minute…": "वीडियो बन रहा है। इसमें एक मिनट लग सकता है…",
    "The video is ready and is downloading.": "वीडियो तैयार है और डाउनलोड हो रहा है।",
    "The video couldn’t be made. Please try again in a minute.": "वीडियो नहीं बन सका। एक मिनट बाद फिर कोशिश करें।",
    "Another video is being made. Please try again in a minute.": "एक और वीडियो बन रहा है। एक मिनट बाद फिर कोशिश करें।",
    "Delete this saved test? Its link will stop working for everyone.": "यह सहेजी हुई जाँच मिटा दें? इसका लिंक सबके लिए काम करना बंद कर देगा।",
    "The saved test was deleted. Its link no longer works.": "सहेजी हुई जाँच मिटा दी गई। अब इसका लिंक काम नहीं करेगा।",
    "Only the person who saved this test can delete it.": "यह जाँच सिर्फ़ वही मिटा सकता है जिसने इसे सहेजा था।",
    "This saved test is no longer available.": "यह सहेजी हुई जाँच अब उपलब्ध नहीं है।",
    "There is no room to save more tests right now, so this one wasn’t saved.": "अभी और जाँच सहेजने की जगह नहीं है, इसलिए यह नहीं सहेजी गई।",
    "This test couldn’t be saved.": "यह जाँच सहेजी नहीं जा सकी।",
    "Website": "वेबसाइट",
    "Visitor": "विज़िटर",
    "Date": "तारीख़",
    "Result": "नतीजा",
    "Every step": "हर कदम",
    "Skip to every step": "सीधे हर कदम पर जाएँ",
    "This file works without the internet. It holds a saved test as text, with a picture for each step.":
        "यह फ़ाइल बिना इंटरनेट के चलती है। इसमें सहेजी हुई जाँच टेक्स्ट के रूप में है, और कदमों की तस्वीरें भी हैं।",
    "The page after step {n}": "कदम {n} के बाद पेज",
    "The page after step {n}. A pink outline marks the item described in this step.":
        "कदम {n} के बाद पेज। गुलाबी घेरा इस कदम में बताई गई चीज़ को दिखाता है।",
    "The page at normal size on the left and at 200% zoom on the right.": "बाईं ओर पेज सामान्य आकार में और दाईं ओर 200% ज़ूम पर।",
    "The page at normal size on the left and at 200% zoom on the right, with the problems outlined in pink.":
        "बाईं ओर पेज सामान्य आकार में और दाईं ओर 200% ज़ूम पर, समस्याएँ गुलाबी घेरे में।",

    # ---- The live view ----
    "Step {n}:": "कदम {n}:",
    "Step {n}": "कदम {n}",
    "Step {n} of {m}": "{m} में से कदम {n}",
    "Step {n} of up to {m}": "कदम {n}, ज़्यादा से ज़्यादा {m}",
    "Steps {n} to {m}. {latest}": "कदम {n} से {m}। {latest}",
    "Waiting for the first step…": "पहले कदम का इंतज़ार…",
    "{n} steps in total": "कुल {n} कदम",
    "What a blind visitor hears": "नेत्रहीन विज़िटर क्या सुनता है",
    "Where the keyboard goes": "कीबोर्ड कहाँ जाता है",
    "What Open Door is checking": "Open Door क्या जाँच रहा है",
    "The pink outline shows where the keyboard is.": "गुलाबी घेरा दिखाता है कि कीबोर्ड कहाँ है।",
    "The pink outline shows the problem described in the step.": "गुलाबी घेरा कदम में बताई गई समस्या दिखाता है।",
    "Recorded test: {who}": "रिकॉर्ड की हुई जाँच: {who}",
    "Testing: {title}": "पेज: {title}",
    "Task: {task}": "काम: {task}",
    "Check: {task}": "जाँच: {task}",
    "Recorded on {date}, and no AI is running now.": "{date} को रिकॉर्ड की गई, और अभी कोई AI नहीं चल रहा।",
    "Opening the website…": "वेबसाइट खुल रही है…",
    "Recorded test started.": "रिकॉर्ड की हुई जाँच शुरू हुई।",
    "Test started.": "जाँच शुरू हुई।",
    "To end it early, use the Stop test button.": "बीच में बंद करने के लिए “जाँच रोकें” बटन दबाएँ।",
    "Test finished. {verdict}. The results are below.": "जाँच पूरी हुई। {verdict}। नतीजे नीचे हैं।",
    "Test stopped": "जाँच रोकी गई",
    "The test was stopped before the first step.": "जाँच पहले कदम से पहले ही रोक दी गई।",
    "Stopped after {n} steps": "{n} कदम के बाद रोकी गई",
    "The test stopped.": "जाँच रुक गई।",
    "Stopping…": "रोका जा रहा है…",
    "Stopping after the current step.": "मौजूदा कदम के बाद रुक जाएगी।",
    "Show code": "कोड दिखाएँ",
    "Hide code": "कोड छिपाएँ",
    "Before": "पहले",
    "After": "बाद में",
    "(shortened)": "(छोटा किया गया)",
    "And {n} more like these.": "और ऐसे ही {n} और।",
    "Names are suggested from the page’s code, so check that each one is right.":
        "नाम पेज के कोड से सुझाए गए हैं, इसलिए देख लें कि हर नाम सही है।",
    "Why this matters": "यह क्यों ज़रूरी है",
    "How to fix it": "इसे कैसे ठीक करें",
    "Where we found it": "यह कहाँ मिली",
    "You asked:": "आपने पूछा:",
    "Answer:": "जवाब:",
    "Answer: {answer}": "जवाब: {answer}",
    "Thinking…": "सोच रहा है…",
    "Asking the AI. The answer will be read out when it arrives.": "AI से पूछा जा रहा है। जवाब आते ही पढ़कर सुनाया जाएगा।",
    "1 question left for this report.": "इस रिपोर्ट के लिए 1 सवाल बाकी है।",
    "{n} questions left for this report.": "इस रिपोर्ट के लिए {n} सवाल बाकी हैं।",
    "You’ve used all the questions for this report.": "आप इस रिपोर्ट के सारे सवाल पूछ चुके हैं।",
    "Type a question, or choose one of the quick questions.": "कोई सवाल लिखें, या झटपट सवालों में से चुनें।",
    "Open Door is not answering. Check that app.py is still running.": "Open Door जवाब नहीं दे रहा। देखें कि app.py चल रहा है।",
    "Open Door is not answering, so the test was not stopped.": "Open Door जवाब नहीं दे रहा, इसलिए जाँच रोकी नहीं गई।",
    "Lost contact with Open Door. Check that app.py is still running.": "Open Door से संपर्क टूट गया। देखें कि app.py चल रहा है।",
    "This test is no longer available. Please start it again.": "यह जाँच अब उपलब्ध नहीं है। कृपया इसे फिर शुरू करें।",
    "A test is running. You can start yours when it finishes.": "एक जाँच चल रही है। उसके पूरा होने पर आप अपनी शुरू कर सकते हैं।",
    "The other test has finished. You can start yours now.": "दूसरी जाँच पूरी हो गई। अब आप अपनी शुरू कर सकते हैं।",

    # ---- Answers from the server ----
    "Our example: a blanket charity with hidden problems": "हमारा उदाहरण: छिपी समस्याओं वाली कंबल संस्था",
    "Our example, fixed: the same charity after repairs": "हमारा सुधारा हुआ उदाहरण: वही संस्था, सुधार के बाद",
    "Your pasted page": "आपका पेस्ट किया हुआ पेज",
    "Press Tab through the page, with no mouse": "बिना माउस के, पूरे पेज पर Tab दबाना",
    "Read the page at 200% zoom and 320 pixels wide": "पेज को 200% ज़ूम और 320 पिक्सेल चौड़ाई पर पढ़ना",
    "Choose who the page should be tested for.": "चुनें कि पेज किसके लिए जाँचा जाए।",
    "Choose a website to test.": "जाँचने के लिए वेबसाइट चुनें।",
    "Paste a website link, or choose one of our examples.": "वेबसाइट का लिंक पेस्ट करें, या हमारा कोई उदाहरण चुनें।",
    "Paste your page’s HTML first.": "पहले अपने पेज का HTML पेस्ट करें।",
    "That page is too big. The most you can paste is {n} KB.": "यह पेज बहुत बड़ा है। आप ज़्यादा से ज़्यादा {n} KB पेस्ट कर सकते हैं।",
    "That doesn’t look like HTML. Open your page, press Ctrl+U to see its code, then copy all of it.":
        "यह HTML जैसा नहीं लगता। अपना पेज खोलें, उसका कोड देखने के लिए Ctrl+U दबाएँ, फिर पूरा कोड कॉपी करें।",
    "Choose a task, or type your own.": "कोई काम चुनें, या अपना लिखें।",
    "Only the person who started this test can stop it.": "यह जाँच सिर्फ़ वही रोक सकता है जिसने इसे शुरू किया।",
    "There is no recording of this test yet.": "इस जाँच की अभी कोई रिकॉर्डिंग नहीं है।",
    "Please wait {n} more second[s] before your next test.": "अगली जाँच से पहले कृपया {n} सेकंड और रुकें।",
    "Please wait {n} more second[s] before your next live AI test.": "अगली AI जाँच से पहले कृपया {n} सेकंड और रुकें।",
    "You can watch a recorded test while you wait.": "तब तक आप रिकॉर्ड की हुई जाँच देख सकते हैं।",
    "You can also watch a recorded test below.": "आप नीचे रिकॉर्ड की हुई जाँच भी देख सकते हैं।",
    "All {n} live AI tests for today have been used. Please come back tomorrow, or test for keyboard-only or low vision visitors, which don’t use the AI.":
        "आज की सभी {n} AI जाँचें हो चुकी हैं। कृपया कल फिर आएँ, या सिर्फ़ कीबोर्ड या कम दृष्टि वाली जाँच करें, जिनमें AI नहीं लगता।",
    "The test took too long and was stopped. Please try again.": "जाँच में बहुत समय लगा, इसलिए उसे रोक दिया गया। कृपया फिर कोशिश करें।",
    "The test could not finish. Please try again in a minute.": "जाँच पूरी नहीं हो सकी। कृपया एक मिनट बाद फिर कोशिश करें।",
    "The AI service has reached its usage limit, so the test stopped early. This says nothing about the website. Please try again later.":
        "AI सेवा की इस्तेमाल की सीमा पूरी हो गई, इसलिए जाँच बीच में रुक गई। इससे वेबसाइट के बारे में कुछ पता नहीं चलता। कृपया बाद में फिर कोशिश करें।",
    "The AI service stopped answering, so the test stopped early. This says nothing about the website. Please try again in a minute.":
        "AI सेवा ने जवाब देना बंद कर दिया, इसलिए जाँच बीच में रुक गई। इससे वेबसाइट के बारे में कुछ पता नहीं चलता। कृपया एक मिनट बाद फिर कोशिश करें।",
    "This report is no longer available. Run the test again to ask about it.": "यह रिपोर्ट अब उपलब्ध नहीं है। इसके बारे में पूछने के लिए जाँच फिर चलाएँ।",
    "You’ve asked all {n} questions about this report.": "आप इस रिपोर्ट के बारे में सभी {n} सवाल पूछ चुके हैं।",
    "All of today’s questions have been used. Please come back tomorrow.": "आज के सारे सवाल पूछे जा चुके हैं। कृपया कल फिर आएँ।",
    "Please wait for the answer to your last question.": "कृपया अपने पिछले सवाल के जवाब का इंतज़ार करें।",
    "The AI is busy right now. Please try again in a minute.": "AI अभी व्यस्त है। कृपया एक मिनट बाद फिर कोशिश करें।",
    "Questions need the AI, which isn't set up on this server.": "सवालों के लिए AI चाहिए, जो इस सर्वर पर चालू नहीं है।",
    "The AI couldn’t answer just now. Please try again in a minute. This question wasn’t counted.":
        "AI अभी जवाब नहीं दे सका। कृपया एक मिनट बाद फिर कोशिश करें। यह सवाल गिना नहीं गया।",
    "The AI gave an empty answer. Please try asking another way. This question wasn’t counted.":
        "AI ने खाली जवाब दिया। कृपया सवाल दूसरे ढंग से पूछें। यह सवाल गिना नहीं गया।",
    "Please keep your question under {n} characters.": "कृपया सवाल {n} अक्षरों से छोटा रखें।",
    "Explain this simply": "इसे आसान शब्दों में समझाएँ",
    "Which problem should I fix first?": "मुझे सबसे पहले कौन-सी समस्या ठीक करनी चाहिए?",
    "Write an email to my web developer about these problems": "इन समस्याओं के बारे में मेरे वेब डेवलपर को ईमेल लिखें",
    "Some of this page’s styles couldn’t load, because their links only work on its own website, so it may have looked different here.":
        "इस पेज के कुछ स्टाइल लोड नहीं हो सके, क्योंकि उनके लिंक सिर्फ़ उसकी अपनी वेबसाइट पर काम करते हैं। इसलिए यहाँ पेज अलग दिखा हो सकता है।",

    # ---- Why a site can't be tested ----
    "If it’s your page, choose “Paste your page’s HTML” in Step 1 to test it anyway.":
        "अगर यह आपका पेज है, तो भी जाँचने के लिए चरण 1 में “अपने पेज का HTML पेस्ट करें” चुनें।",
    "That address doesn’t exist: no website was found with that name. Check the spelling, or copy the link from your browser’s address bar.":
        "यह पता मौजूद नहीं है: इस नाम की कोई वेबसाइट नहीं मिली। स्पेलिंग जाँचें, या अपने ब्राउज़र के एड्रेस बार से लिंक कॉपी करें।",
    "We couldn’t look up that address just now. Check the spelling, then try again in a minute.":
        "हम अभी यह पता नहीं खोज सके। स्पेलिंग जाँचें, फिर एक मिनट बाद कोशिश करें।",
    "That address is private or internal, so Open Door won’t open it.": "यह पता निजी या आंतरिक है, इसलिए Open Door इसे नहीं खोलेगा।",
    "That website took too long to answer, so we stopped waiting. It may be busy or down. Check that it opens in your own browser, then try again in a few minutes.":
        "वेबसाइट ने जवाब देने में बहुत देर लगाई, इसलिए हमने इंतज़ार बंद कर दिया। वह व्यस्त या बंद हो सकती है। देखें कि वह आपके ब्राउज़र में खुलती है या नहीं, फिर कुछ मिनट बाद कोशिश करें।",
    "That address exists, but no website is answering there. It may be down. Check that it opens in your own browser, then try again later.":
        "यह पता मौजूद है, पर वहाँ कोई वेबसाइट जवाब नहीं दे रही। वह बंद हो सकती है। देखें कि वह आपके ब्राउज़र में खुलती है या नहीं, फिर बाद में कोशिश करें।",
    "That website closed the connection without sending a page. It may be down, or it may block automated testing. Check that it opens in your own browser.":
        "वेबसाइट ने पेज भेजे बिना कनेक्शन बंद कर दिया। वह बंद हो सकती है, या अपने-आप होने वाली जाँच रोकती हो सकती है। देखें कि वह आपके ब्राउज़र में खुलती है या नहीं।",
    "We couldn’t make a secure connection to that website, because of a problem with its security certificate or settings. The site’s owner needs to fix this.":
        "हम उस वेबसाइट से सुरक्षित कनेक्शन नहीं बना सके, क्योंकि उसके सुरक्षा सर्टिफ़िकेट या सेटिंग में गड़बड़ है। इसे साइट के मालिक को ठीक करना होगा।",
    "That website keeps sending visitors round in a circle, so the page never opens. Try the link of a different page on the site.":
        "वह वेबसाइट विज़िटर को गोल-गोल घुमाती रहती है, इसलिए पेज कभी नहीं खुलता। साइट के किसी दूसरे पेज का लिंक आज़माएँ।",
    "That link opens a file to download, not a web page. Try the link of a page instead.":
        "यह लिंक वेब पेज नहीं, डाउनलोड होने वाली फ़ाइल खोलता है। इसकी जगह किसी पेज का लिंक आज़माएँ।",
    "We couldn’t open that website, and we couldn’t tell why. Check that it opens in your own browser, then try again.":
        "हम वह वेबसाइट नहीं खोल सके, और कारण पता नहीं चला। देखें कि वह आपके ब्राउज़र में खुलती है या नहीं, फिर कोशिश करें।",
    "That website blocks automated testing: it showed a “prove you’re human” check instead of the page. Open Door doesn’t try to get past these.":
        "वह वेबसाइट अपने-आप होने वाली जाँच रोकती है: उसने पेज की जगह “साबित करें कि आप इंसान हैं” वाली जाँच दिखाई। Open Door इसे पार करने की कोशिश नहीं करता।",
    "That page needs a password or sign-in (error 401), so Open Door can’t see it.":
        "उस पेज के लिए पासवर्ड या साइन-इन चाहिए (त्रुटि 401), इसलिए Open Door उसे नहीं देख सकता।",
    "That website is turning away automated visitors because it has had too many requests (error 429). Wait a while before trying again.":
        "बहुत ज़्यादा अनुरोध आने से वह वेबसाइट अपने-आप आने वाले विज़िटर लौटा रही है (त्रुटि 429)। कुछ देर रुककर फिर कोशिश करें।",
    "That website blocks automated testing: it refused to show us the page (error {n}).":
        "वह वेबसाइट अपने-आप होने वाली जाँच रोकती है: उसने हमें पेज दिखाने से मना कर दिया (त्रुटि {n})।",
    "The website is there, but that page isn’t (error {n}). Check the link, or try the site’s home page.":
        "वेबसाइट तो है, पर वह पेज नहीं है (त्रुटि {n})। लिंक जाँचें, या साइट का होम पेज आज़माएँ।",
    "That website has a problem of its own and answered with an error ({n}). This isn’t about your link. Try again later.":
        "उस वेबसाइट में अपनी ही कोई गड़बड़ है और उसने त्रुटि ({n}) भेजी। समस्या आपके लिंक में नहीं है। बाद में फिर कोशिश करें।",
    "That website answered with an error ({n}) instead of a page. Check the link, or try another page.":
        "वेबसाइट ने पेज की जगह त्रुटि ({n}) भेजी। लिंक जाँचें, या कोई दूसरा पेज आज़माएँ।",
    "Only http and https links can be tested.": "सिर्फ़ http और https लिंक जाँचे जा सकते हैं।",
    "That doesn’t look like a website link. Try something like https://example.org":
        "यह वेबसाइट का लिंक नहीं लगता। कुछ ऐसा आज़माएँ: https://example.org",
    "Your pasted page took too long to load. Try again without its largest scripts.":
        "आपका पेस्ट किया हुआ पेज लोड होने में बहुत समय लगा। उसकी सबसे बड़ी स्क्रिप्ट हटाकर फिर कोशिश करें।",
    "We couldn’t load your pasted page. Check that you copied all of its HTML.":
        "हम आपका पेस्ट किया हुआ पेज लोड नहीं कर सके। देखें कि आपने पूरा HTML कॉपी किया है।",
    "Your pasted page sends visitors straight to another address, so we couldn’t test it here. Remove that redirect, or paste the link of the page it goes to.":
        "आपका पेस्ट किया हुआ पेज विज़िटर को सीधे किसी और पते पर भेज देता है, इसलिए हम उसे यहाँ नहीं जाँच सके। वह रीडायरेक्ट हटाएँ, या जिस पेज पर वह जाता है उसका लिंक पेस्ट करें।",

    # ---- Results ----
    "A blind visitor could finish this task": "नेत्रहीन विज़िटर यह काम पूरा कर सका",
    "A blind visitor could not finish this task": "नेत्रहीन विज़िटर यह काम पूरा नहीं कर सका",
    "The AI reports that a blind visitor could finish this task": "AI के अनुसार नेत्रहीन विज़िटर यह काम पूरा कर सका",
    "The AI reports that a blind visitor could not finish this task": "AI के अनुसार नेत्रहीन विज़िटर यह काम पूरा नहीं कर सका",
    "A keyboard-only visitor could use this page": "सिर्फ़ कीबोर्ड इस्तेमाल करने वाला विज़िटर यह पेज इस्तेमाल कर सकता है",
    "A keyboard-only visitor would run into problems on this page": "सिर्फ़ कीबोर्ड इस्तेमाल करने वाले विज़िटर को इस पेज पर दिक्कतें आएँगी",
    "A visitor with low vision could read this page": "कम दृष्टि वाला विज़िटर यह पेज पढ़ सकता है",
    "A visitor with low vision would struggle to read this page": "कम दृष्टि वाले विज़िटर को यह पेज पढ़ने में मुश्किल होगी",
    "The AI took {n} steps. The last thing it heard was “{heard}”.": "AI ने {n} कदम चलाए। उसने आख़िरी बार यह सुना: “{heard}”।",
    "It stopped at our step limit, so more time might have helped.": "यह हमारी कदमों की सीमा पर रुका, इसलिए ज़्यादा समय से मदद मिल सकती थी।",
    "It stopped at our 3-minute limit, so more time might have helped.": "यह हमारी 3 मिनट की सीमा पर रुका, इसलिए ज़्यादा समय से मदद मिल सकती थी।",
    "On your own page we can’t confirm the result with code, so treat it as the AI’s opinion.":
        "आपके अपने पेज पर हम नतीजे की पुष्टि कोड से नहीं कर सकते, इसलिए इसे AI की राय मानें।",
    "On a real website we can’t confirm the result with code, so treat it as the AI’s opinion.":
        "असली वेबसाइट पर हम नतीजे की पुष्टि कोड से नहीं कर सकते, इसलिए इसे AI की राय मानें।",
    "Confirmed by code: we checked whether the example page received the request.": "कोड से पुष्टि की गई: हमने जाँचा कि उदाहरण पेज को अनुरोध मिला या नहीं।",
    "Where it finished, step {n}: heard “{heard}”": "जहाँ काम पूरा हुआ, कदम {n}: सुना “{heard}”",
    "Where it got stuck, step {n}: heard “{heard}”": "जहाँ वह अटका, कदम {n}: सुना “{heard}”",
    "Where it stopped, step {n}: heard “{heard}”": "जहाँ वह रुका, कदम {n}: सुना “{heard}”",
    "The first problem, step {n}: {line}": "पहली समस्या, कदम {n}: {line}",
    "The last step, step {n}: {line}": "आख़िरी कदम, कदम {n}: {line}",
    "Normal size and 200% zoom, side by side": "सामान्य आकार और 200% ज़ूम, साथ-साथ",
    "What to fix": "क्या ठीक करना है",
    "No problems found by the code check": "कोड जाँच में कोई समस्या नहीं मिली",
    "We couldn’t check this page’s code": "हम इस पेज का कोड नहीं जाँच सके",
    "The page took too long to check, so there is no problem list this time.": "पेज जाँचने में बहुत समय लगा, इसलिए इस बार समस्याओं की सूची नहीं है।",
    "Found on this page by code, not by the AI.": "इस पेज पर कोड ने ढूँढी हैं, AI ने नहीं।",
    "Found on the first page by code, not by the AI.": "पहले पेज पर कोड ने ढूँढी हैं, AI ने नहीं।",
    "We found no unnamed buttons, links or text boxes on this page, and nothing that needs a mouse.":
        "इस पेज पर बिना नाम का कोई बटन, लिंक या टेक्स्ट बॉक्स नहीं मिला, और ऐसा कुछ नहीं मिला जिसके लिए माउस ज़रूरी हो।",
    "We found no unnamed buttons, links or text boxes on the first page, and nothing that needs a mouse.":
        "पहले पेज पर बिना नाम का कोई बटन, लिंक या टेक्स्ट बॉक्स नहीं मिला, और ऐसा कुछ नहीं मिला जिसके लिए माउस ज़रूरी हो।",
    "Everything clickable could be reached with Tab, each item showed where the keyboard was, nothing trapped the keyboard, and the order followed the page.":
        "क्लिक होने वाली हर चीज़ तक Tab से पहुँचा जा सका, हर चीज़ ने दिखाया कि कीबोर्ड कहाँ है, कीबोर्ड कहीं नहीं फँसा, और क्रम पेज के हिसाब से रहा।",
    "All the text we could measure was dark enough, nothing made the page scroll sideways, and no text was cut off or overlapping.":
        "जितना टेक्स्ट नापा जा सका वह सब काफ़ी गहरा था, पेज बाएँ-दाएँ नहीं खिसका, और कोई टेक्स्ट कटा हुआ या एक-दूसरे पर चढ़ा हुआ नहीं था।",
    "Other kinds of problems are still possible.": "दूसरी तरह की समस्याएँ फिर भी हो सकती हैं।",

    # ---- Screen reader steps ----
    "{action}, heard “{heard}”": "{action}, सुना “{heard}”",
    "This form was not sent, because Open Door only tests pages and never sends real forms.":
        "यह फ़ॉर्म नहीं भेजा गया, क्योंकि Open Door सिर्फ़ पेज जाँचता है और असली फ़ॉर्म कभी नहीं भेजता।",
    "This form was not sent, because Open Door never sends forms on real websites.":
        "यह फ़ॉर्म नहीं भेजा गया, क्योंकि Open Door असली वेबसाइटों पर कभी फ़ॉर्म नहीं भेजता।",
    "The page is still loading.": "पेज अभी लोड हो रहा है।",

    # ---- Problems found by the screen reader check ----
    "1 button has no name": "1 बटन का कोई नाम नहीं है",
    "{n} buttons have no name": "{n} बटनों का कोई नाम नहीं है",
    "A screen reader just says “button”. A blind visitor has to press it and hope.":
        "स्क्रीन रीडर सिर्फ़ “बटन” बोलता है। नेत्रहीन विज़िटर को उसे दबाकर अंदाज़ा लगाना पड़ता है।",
    "Give each button a short name that says what it does.": "हर बटन को एक छोटा नाम दें जो बताए कि वह क्या करता है।",
    "1 link has no name": "1 लिंक का कोई नाम नहीं है",
    "{n} links have no name": "{n} लिंक का कोई नाम नहीं है",
    "A screen reader just says “link”. A blind visitor can’t tell where it leads.":
        "स्क्रीन रीडर सिर्फ़ “लिंक” बोलता है। नेत्रहीन विज़िटर नहीं जान सकता कि वह कहाँ ले जाता है।",
    "Give each link a short name that says where it goes.": "हर लिंक को एक छोटा नाम दें जो बताए कि वह कहाँ ले जाता है।",
    "1 text box has no label": "1 टेक्स्ट बॉक्स का कोई लेबल नहीं है",
    "{n} text boxes have no label": "{n} टेक्स्ट बॉक्स का कोई लेबल नहीं है",
    "A screen reader just says “text box”. A blind visitor can’t tell what to type, so their details may end up in the wrong place.":
        "स्क्रीन रीडर सिर्फ़ “टेक्स्ट बॉक्स” बोलता है। नेत्रहीन विज़िटर नहीं जान सकता कि क्या लिखना है, इसलिए उनकी जानकारी ग़लत जगह जा सकती है।",
    "Connect a label to each box so its name is read aloud.": "हर बॉक्स से एक लेबल जोड़ें ताकि उसका नाम पढ़कर सुनाया जाए।",
    "1 item only works with a mouse": "1 चीज़ सिर्फ़ माउस से चलती है",
    "{n} items only work with a mouse": "{n} चीज़ें सिर्फ़ माउस से चलती हैं",
    "The Tab key skips over them. Anyone using a keyboard or screen reader can’t choose them at all.":
        "Tab कुंजी इन्हें छोड़ देती है। कीबोर्ड या स्क्रीन रीडर इस्तेमाल करने वाला कोई भी इन्हें चुन ही नहीं सकता।",
    "Turn them into real buttons, which work with a mouse, a keyboard and a screen reader.":
        "इन्हें असली बटन बनाएँ, जो माउस, कीबोर्ड और स्क्रीन रीडर तीनों से चलते हैं।",
    'The box next to "{any}" has no label connected to it.': '"{any}" के पास वाले बॉक्स से कोई लेबल नहीं जुड़ा है।',
    "A text box has no label connected to it.": "एक टेक्स्ट बॉक्स से कोई लेबल नहीं जुड़ा है।",
    'A blind person hears only "text box" and cannot tell what to type.': 'नेत्रहीन व्यक्ति सिर्फ़ "टेक्स्ट बॉक्स" सुनता है और नहीं जान सकता कि क्या लिखना है।',
    "A button has no name.": "एक बटन का कोई नाम नहीं है।",
    "A link has no name.": "एक लिंक का कोई नाम नहीं है।",
    'A blind person hears only "button" and cannot tell what it does.': 'नेत्रहीन व्यक्ति सिर्फ़ "बटन" सुनता है और नहीं जान सकता कि वह क्या करता है।',
    'A blind person hears only "link" and cannot tell what it does.': 'नेत्रहीन व्यक्ति सिर्फ़ "लिंक" सुनता है और नहीं जान सकता कि वह क्या करता है।',
    'Its code suggests the name "{any}"; please check that this is right.': 'इसका कोड "{any}" नाम सुझाता है; कृपया देख लें कि यह सही है।',
    'An item with no name (under "{any2}") only works with a mouse.': 'बिना नाम की एक चीज़ ("{any2}" के नीचे) सिर्फ़ माउस से चलती है।',
    "An item with no name only works with a mouse.": "बिना नाम की एक चीज़ सिर्फ़ माउस से चलती है।",
    '"{any}" (under "{any2}") only works with a mouse.': '"{any}" ("{any2}" के नीचे) सिर्फ़ माउस से चलता है।',
    '"{any}" only works with a mouse.': '"{any}" सिर्फ़ माउस से चलता है।',
    "The Tab key skips it, so a person using a keyboard or screen reader cannot choose it.":
        "Tab कुंजी इसे छोड़ देती है, इसलिए कीबोर्ड या स्क्रीन रीडर इस्तेमाल करने वाला इसे नहीं चुन सकता।",

    # ---- Keyboard check ----
    "1 clickable item can’t be reached with the keyboard": "क्लिक होने वाली 1 चीज़ तक कीबोर्ड से नहीं पहुँचा जा सकता",
    "{n} clickable items can’t be reached with the keyboard": "क्लिक होने वाली {n} चीज़ों तक कीबोर्ड से नहीं पहुँचा जा सकता",
    "Pressing Tab skips over them, so anyone who can’t use a mouse can’t choose them at all.":
        "Tab दबाने पर ये छूट जाती हैं, इसलिए जो माउस नहीं चला सकता वह इन्हें चुन ही नहीं सकता।",
    "Use real buttons and links, which the keyboard reaches by itself. Never put tabindex=\"-1\" on something people need to click.":
        "असली बटन और लिंक इस्तेमाल करें, जिन तक कीबोर्ड अपने-आप पहुँचता है। जिस चीज़ पर लोगों को क्लिक करना है उस पर tabindex=\"-1\" कभी न लगाएँ।",
    "The keyboard gets stuck in a loop": "कीबोर्ड एक घेरे में फँस जाता है",
    "Pressing Tab keeps going round the same few items, so a keyboard user can never reach the rest of the page.":
        "Tab दबाने पर वही कुछ चीज़ें बार-बार आती हैं, इसलिए कीबोर्ड इस्तेमाल करने वाला बाकी पेज तक कभी नहीं पहुँच सकता।",
    "Let Tab move on through the whole page. Only keep the keyboard inside a pop-up while it is open, and let the Escape key close it.":
        "Tab को पूरे पेज पर आगे बढ़ने दें। कीबोर्ड को पॉप-अप के अंदर सिर्फ़ तब तक रखें जब तक वह खुला हो, और Escape कुंजी से उसे बंद होने दें।",
    "1 item shows no sign of the keyboard": "1 चीज़ पर कीबोर्ड का कोई निशान नहीं दिखता",
    "{n} items show no sign of the keyboard": "{n} चीज़ों पर कीबोर्ड का कोई निशान नहीं दिखता",
    "When the keyboard lands on them, nothing on the screen changes, so a sighted keyboard user can’t tell where they are.":
        "जब कीबोर्ड इन पर आता है तो स्क्रीन पर कुछ नहीं बदलता, इसलिए देख सकने वाला कीबोर्ड उपयोगकर्ता भी नहीं जान सकता कि वह कहाँ है।",
    "Don’t remove the focus outline (outline: none). If you restyle it, keep it easy to see, for example a thick outline in a colour that stands out:":
        "फ़ोकस का घेरा न हटाएँ (outline: none)। अगर उसका रूप बदलें, तो उसे आसानी से दिखने लायक रखें, जैसे अलग दिखने वाले रंग का मोटा घेरा:",
    "The order jumps around in 1 place": "क्रम 1 जगह उछलता है",
    "The order jumps around in {n} places": "क्रम {n} जगहों पर उछलता है",
    "People expect Tab to move through the page in reading order, top to bottom. Jumps make them lose their place and miss things.":
        "लोग उम्मीद करते हैं कि Tab पेज पर पढ़ने के क्रम में, ऊपर से नीचे चले। उछलने से वे अपनी जगह भूल जाते हैं और चीज़ें छूट जाती हैं।",
    "Put items in the page code in the order they appear on screen, and don’t use tabindex values above 0.":
        "पेज के कोड में चीज़ें उसी क्रम में रखें जिसमें वे स्क्रीन पर दिखती हैं, और 0 से बड़ा tabindex इस्तेमाल न करें।",
    "Opened the page and found {n} thing[s] that can be clicked. Now pressing Tab, with no mouse.":
        "पेज खोला और क्लिक होने वाली {n} चीज़ें मिलीं। अब बिना माउस के Tab दबाया जा रहा है।",
    "Tab → back to the top of the page. The keyboard went round the whole page in {n} press[es].":
        "Tab → वापस पेज की शुरुआत पर। कीबोर्ड ने {n} बार दबाने में पूरे पेज का चक्कर लगाया।",
    "Tab → {item} again.": "Tab → फिर से {item}।",
    "Tab → {item}": "Tab → {item}",
    "Focus visible ✓": "फ़ोकस दिखता है ✓",
    "Focus not visible ✗ (off the screen)": "फ़ोकस नहीं दिखता ✗ (स्क्रीन से बाहर)",
    "Focus not visible ✗": "फ़ोकस नहीं दिखता ✗",
    "Focus visible: couldn’t compare, because the item moved": "फ़ोकस: तुलना नहीं हो सकी, क्योंकि चीज़ अपनी जगह से हिल गई",
    "Problem: {item}": "समस्या: {item}",
    "Never reached: {item}": "यहाँ कभी नहीं पहुँचा: {item}",
    "Stopped after {n} presses, our limit. The rest of the page was not checked.": "{n} बार दबाने के बाद रुका, जो हमारी सीमा है। बाकी पेज नहीं जाँचा गया।",
    "The keyboard lands on the {item}, but it is off the screen or too small to see.": "कीबोर्ड {item} पर पहुँचता है, पर वह स्क्रीन से बाहर है या इतना छोटा है कि दिखता नहीं।",
    "Nothing on the screen changes when the keyboard is on the {item}.": "जब कीबोर्ड {item} पर होता है तो स्क्रीन पर कुछ नहीं बदलता।",
    "After the {item}, Tab jumps back up the page to the {item2}.": "{item} के बाद Tab उछलकर पेज पर वापस ऊपर {item2} पर चला जाता है।",
    "The {item} has tabindex=\"{any}\", which pulls it out of the normal order.": "{item} पर tabindex=\"{any}\" लगा है, जो उसे सामान्य क्रम से बाहर कर देता है।",
    "“{text}” (under “{text2}”) can be clicked, but Tab never reaches it.": "“{text}” (“{text2}” के नीचे) पर क्लिक किया जा सकता है, पर Tab वहाँ कभी नहीं पहुँचता।",
    "“{text}” can be clicked, but Tab never reaches it.": "“{text}” पर क्लिक किया जा सकता है, पर Tab वहाँ कभी नहीं पहुँचता।",
    "A {role} with no name (under “{text2}”) can be clicked, but Tab never reaches it.": "बिना नाम के {role} (“{text2}” के नीचे) पर क्लिक किया जा सकता है, पर Tab वहाँ कभी नहीं पहुँचता।",
    "A {role} with no name can be clicked, but Tab never reaches it.": "बिना नाम के {role} पर क्लिक किया जा सकता है, पर Tab वहाँ कभी नहीं पहुँचता।",
    "Pressing Tab on the {item} does nothing: the keyboard stays there.": "{item} पर Tab दबाने से कुछ नहीं होता: कीबोर्ड वहीं रहता है।",
    "After the {item}, Tab goes back to the {item2} and keeps going round the same {n} items, so the rest of the page can’t be reached.":
        "{item} के बाद Tab वापस {item2} पर जाता है और उन्हीं {n} चीज़ों में घूमता रहता है, इसलिए बाकी पेज तक नहीं पहुँचा जा सकता।",
    "Open Door pressed Tab {n} time[s] and went round the whole page. It reached {n2} of the {m} clickable items it found.":
        "Open Door ने {n} बार Tab दबाया और पूरे पेज का चक्कर लगाया। क्लिक होने वाली {m} चीज़ों में से वह {n2} तक पहुँचा।",
    "Open Door pressed Tab {n} time[s], then stopped because the keyboard was going round in a loop. It reached {n2} items.":
        "Open Door ने {n} बार Tab दबाया, फिर रुक गया क्योंकि कीबोर्ड एक घेरे में घूम रहा था। वह {n2} चीज़ों तक पहुँचा।",
    "Open Door pressed Tab {n} time[s], then stopped because the keyboard could not move on. It reached {n2} items.":
        "Open Door ने {n} बार Tab दबाया, फिर रुक गया क्योंकि कीबोर्ड आगे नहीं बढ़ सका। वह {n2} चीज़ों तक पहुँचा।",
    "Open Door pressed Tab {n} time[s] and reached {n2} items, then stopped at our limit.": "Open Door ने {n} बार Tab दबाया और {n2} चीज़ों तक पहुँचा, फिर हमारी सीमा पर रुक गया।",
    "Open Door pressed Tab {n} time[s] and reached {n2} items before the test was stopped.": "Open Door ने {n} बार Tab दबाया और जाँच रुकने से पहले {n2} चीज़ों तक पहुँचा।",
    "Every one showed clearly where the keyboard was, in an order that follows the page.": "हर चीज़ ने साफ़ दिखाया कि कीबोर्ड कहाँ है, और क्रम पेज के हिसाब से रहा।",
    "Checked by code, with no AI: after every press of Tab, Open Door compared a picture of the item with and without the keyboard on it.":
        "कोड से जाँचा गया, AI के बिना: हर बार Tab दबाने के बाद Open Door ने चीज़ की दो तस्वीरों की तुलना की, एक कीबोर्ड के साथ और एक बिना।",
    "The hidden request form was opened first, so its controls were checked too.": "छिपा हुआ अनुरोध फ़ॉर्म पहले खोला गया, इसलिए उसके बटन और बॉक्स भी जाँचे गए।",

    # ---- Low vision check ----
    "1 piece of text is too faint to read": "1 जगह टेक्स्ट इतना हल्का है कि पढ़ा नहीं जाता",
    "{n} pieces of text are too faint to read": "{n} जगह टेक्स्ट इतना हल्का है कि पढ़ा नहीं जाता",
    "Pale text on a pale background fades away for people with low vision, and for everyone in bright sunlight or on a cheap screen.":
        "हल्के बैकग्राउंड पर हल्का टेक्स्ट कम दृष्टि वाले लोगों को दिखना बंद हो जाता है, और तेज़ धूप या सस्ती स्क्रीन पर सबको।",
    "Make the text darker, or the background lighter, until the contrast is at least 4.5 to 1 (3 to 1 for large text). We suggest a close colour that passes.":
        "टेक्स्ट को गहरा या बैकग्राउंड को हल्का करें, जब तक कंट्रास्ट कम से कम 4.5:1 न हो (बड़े टेक्स्ट के लिए 3:1)। हम मिलता-जुलता रंग सुझाते हैं जो इस पर खरा उतरता है।",
    "1 item makes the page scroll sideways": "1 चीज़ की वजह से पेज बाएँ-दाएँ खिसकता है",
    "{n} items make the page scroll sideways": "{n} चीज़ों की वजह से पेज बाएँ-दाएँ खिसकता है",
    "When text is zoomed in or the screen is narrow, people have to scroll left and right along every line, and easily lose their place.":
        "टेक्स्ट बड़ा करने पर या छोटी स्क्रीन पर लोगों को हर लाइन के लिए बाएँ-दाएँ खिसकाना पड़ता है, और वे आसानी से अपनी जगह भूल जाते हैं।",
    "Let things shrink to fit the screen: avoid fixed widths, use max-width: 100% instead, and let long text wrap onto the next line.":
        "चीज़ों को स्क्रीन के हिसाब से छोटा होने दें: तय चौड़ाई की जगह max-width: 100% इस्तेमाल करें, और लंबे टेक्स्ट को अगली लाइन में जाने दें।",
    "1 piece of text is cut off": "1 जगह टेक्स्ट कटा हुआ है",
    "{n} pieces of text are cut off": "{n} जगह टेक्स्ट कटा हुआ है",
    "When text gets bigger, a box with a fixed size hides the words that no longer fit, so people never see them.":
        "टेक्स्ट बड़ा होने पर तय आकार का बॉक्स उन शब्दों को छिपा देता है जो उसमें नहीं समाते, इसलिए लोग उन्हें कभी नहीं देख पाते।",
    "Let boxes grow with their text: use min-height instead of height, and don’t use overflow: hidden on boxes that hold text.":
        "बॉक्स को टेक्स्ट के साथ बढ़ने दें: height की जगह min-height इस्तेमाल करें, और टेक्स्ट वाले बॉक्स पर overflow: hidden न लगाएँ।",
    "Text overlaps other text in 1 place": "1 जगह टेक्स्ट दूसरे टेक्स्ट पर चढ़ा हुआ है",
    "Text overlaps other text in {n} places": "{n} जगह टेक्स्ट दूसरे टेक्स्ट पर चढ़ा हुआ है",
    "Words drawn on top of other words can’t be read by anyone, and people who zoom in run into this most.":
        "एक-दूसरे पर चढ़े हुए शब्द कोई नहीं पढ़ सकता, और ज़ूम करने वालों को यह सबसे ज़्यादा झेलना पड़ता है।",
    "Avoid fixed positions for text, so items can move out of each other’s way when there is less room.":
        "टेक्स्ट को तय जगह पर न बाँधें, ताकि जगह कम होने पर चीज़ें एक-दूसरे के रास्ते से हट सकें।",
    "Viewing at 200% zoom. On a 1280-pixel screen, the page is now 640 pixels wide, drawn twice as big.":
        "200% ज़ूम पर देखा जा रहा है। 1280 पिक्सेल की स्क्रीन पर पेज अब 640 पिक्सेल चौड़ा है और दोगुना बड़ा दिखता है।",
    "Checking the layout at 200% zoom: sideways scrolling, and text cut off or overlapping.": "200% ज़ूम पर लेआउट की जाँच: बाएँ-दाएँ खिसकना, और टेक्स्ट का कटना या चढ़ना।",
    "Checking 320px reflow: the page is now 320 pixels wide, the WCAG reflow test. That is like 400% zoom, or a small phone.":
        "320px रीफ़्लो की जाँच: पेज अब 320 पिक्सेल चौड़ा है, जो WCAG की रीफ़्लो जाँच है। यह 400% ज़ूम या छोटे फ़ोन जैसा है।",
    "Checking for sideways scrolling, and text cut off or overlapping, at 320 pixels wide.": "320 पिक्सेल चौड़ाई पर बाएँ-दाएँ खिसकने और टेक्स्ट के कटने या चढ़ने की जाँच।",
    "Checking contrast on {n} piece[s] of text again, at this size.": "इस आकार पर {n} जगह टेक्स्ट का कंट्रास्ट फिर जाँचा जा रहा है।",
    "Checking contrast on {n} piece[s] of text.": "{n} जगह टेक्स्ट का कंट्रास्ट जाँचा जा रहा है।",
    "No new contrast problems at this size.": "इस आकार पर कंट्रास्ट की कोई नई समस्या नहीं।",
    "All {n} that could be measured are dark enough.": "जो {n} नापे जा सके वे सब काफ़ी गहरे हैं।",
    "All {n} that could be measured is dark enough.": "जो {n} नापा जा सका वह काफ़ी गहरा है।",
    "{n} sit on pictures or colour gradients, which code can’t measure.": "{n} तस्वीरों या बदलते रंगों पर हैं, जिन्हें कोड नहीं नाप सकता।",
    "{n} sits on pictures or colour gradients, which code can’t measure.": "{n} तस्वीर या बदलते रंगों पर है, जिसे कोड नहीं नाप सकता।",
    "“{text}” is {any} on {any2}: a contrast of {num} to 1.": "“{text}” का रंग {any2} पर {any} है: कंट्रास्ट {num}:1।",
    "Large text needs at least {num} to 1.": "बड़े टेक्स्ट के लिए कम से कम {num}:1 चाहिए।",
    "Text this size needs at least {num} to 1.": "इस आकार के टेक्स्ट के लिए कम से कम {num}:1 चाहिए।",
    "The box starting “{text}” reaches {n} pixels across, but the page is only {m} pixels wide, so people must scroll sideways.":
        "“{text}” से शुरू होने वाला बॉक्स {n} पिक्सेल तक जाता है, पर पेज सिर्फ़ {m} पिक्सेल चौड़ा है, इसलिए लोगों को बाएँ-दाएँ खिसकाना पड़ता है।",
    "A {role} element reaches {n} pixels across, but the page is only {m} pixels wide, so people must scroll sideways.":
        "एक {role} एलिमेंट {n} पिक्सेल तक जाता है, पर पेज सिर्फ़ {m} पिक्सेल चौड़ा है, इसलिए लोगों को बाएँ-दाएँ खिसकाना पड़ता है।",
    "“{text}” is cut off at 200% zoom: its box is too small for the words.": "“{text}” 200% ज़ूम पर कट जाता है: उसका बॉक्स शब्दों के लिए बहुत छोटा है।",
    "“{text}” is cut off on a 320-pixel-wide screen: its box is too small for the words.": "“{text}” 320 पिक्सेल चौड़ी स्क्रीन पर कट जाता है: उसका बॉक्स शब्दों के लिए बहुत छोटा है।",
    "“{text}” and “{text2}” are drawn on top of each other at 200% zoom.": "“{text}” और “{text2}” 200% ज़ूम पर एक-दूसरे पर चढ़ जाते हैं।",
    "“{text}” and “{text2}” are drawn on top of each other on a 320-pixel-wide screen.": "“{text}” और “{text2}” 320 पिक्सेल चौड़ी स्क्रीन पर एक-दूसरे पर चढ़ जाते हैं।",
    "Problem: the page is {n} pixels wide but the screen is {m}, so people must scroll sideways.": "समस्या: पेज {n} पिक्सेल चौड़ा है पर स्क्रीन {m} की है, इसलिए लोगों को बाएँ-दाएँ खिसकाना पड़ता है।",
    "The page fits the width, with no sideways scrolling.": "पेज चौड़ाई में समा जाता है और बाएँ-दाएँ नहीं खिसकता।",
    "The page fits the width, with no sideways scrolling, and no text is cut off or overlapping.": "पेज चौड़ाई में समा जाता है, बाएँ-दाएँ नहीं खिसकता, और कोई टेक्स्ट कटा या चढ़ा हुआ नहीं है।",
    "The page fits the width, with no sideways scrolling, and nothing new is cut off or overlapping.": "पेज चौड़ाई में समा जाता है, बाएँ-दाएँ नहीं खिसकता, और कुछ भी नया कटा या चढ़ा हुआ नहीं है।",
    "And {n} more like this, listed in the results.": "और ऐसी ही {n} और, जो नतीजों में दी गई हैं।",
    "Comparing the page at normal size with 200% zoom…": "सामान्य आकार और 200% ज़ूम पर पेज की तुलना की जा रही है…",
    "Side by side: normal size on the left, 200% zoom on the right.": "साथ-साथ: बाईं ओर सामान्य आकार, दाईं ओर 200% ज़ूम।",
    "The pink outlines mark the problems found.": "गुलाबी घेरे मिली हुई समस्याएँ दिखाते हैं।",
    "No problems were found to outline.": "घेरने के लिए कोई समस्या नहीं मिली।",
    "The side-by-side picture couldn’t be made this time.": "इस बार साथ-साथ वाली तस्वीर नहीं बन सकी।",
    "Open Door looked at the page at 200% zoom and 320 pixels wide, and checked the contrast of {n} piece[s] of text.":
        "Open Door ने पेज को 200% ज़ूम और 320 पिक्सेल चौड़ाई पर देखा, और {n} जगह टेक्स्ट का कंट्रास्ट जाँचा।",
    "{n} more sit on pictures or colour gradients, which code can’t measure, so check those by eye.": "{n} और तस्वीरों या बदलते रंगों पर हैं, जिन्हें कोड नहीं नाप सकता, इसलिए उन्हें आँखों से जाँचें।",
    "{n} more sits on pictures or colour gradients, which code can’t measure, so check it by eye.": "{n} और तस्वीर या बदलते रंगों पर है, जिसे कोड नहीं नाप सकता, इसलिए उसे आँखों से जाँचें।",
    "All of it was clear enough, the page fit the screen, and no text was cut off or overlapping.": "सब कुछ काफ़ी साफ़ था, पेज स्क्रीन में समा गया, और कोई टेक्स्ट कटा या चढ़ा हुआ नहीं था।",
    "Checked by code, with no AI. Contrast is worked out from the colours the browser actually draws, using the WCAG formula.":
        "कोड से जाँचा गया, AI के बिना। कंट्रास्ट उन रंगों से निकाला गया है जो ब्राउज़र सच में दिखाता है, WCAG के फ़ॉर्मूले से।",
    "The hidden request form was opened first, so it was checked too.": "छिपा हुआ अनुरोध फ़ॉर्म पहले खोला गया, इसलिए वह भी जाँचा गया।",

    # ---- Names of items; these are tried last ----
    "“{text}” {role}": "“{text}” {role}",
    "{role} with no name": "बेनाम {role}",
}

# What Chrome and Open Door call each kind of item
ROLES = {
    "button": "बटन", "link": "लिंक", "text box": "टेक्स्ट बॉक्स", "textbox": "टेक्स्ट बॉक्स", "searchbox": "खोज बॉक्स",
    "combobox": "सूची वाला बॉक्स", "checkbox": "चेकबॉक्स", "radio": "रेडियो बटन", "radio button": "रेडियो बटन",
    "heading": "शीर्षक", "image": "तस्वीर", "img": "तस्वीर", "item": "चीज़", "frame": "फ़्रेम", "list": "सूची",
    "listbox": "सूची", "option": "विकल्प", "tab": "टैब", "menuitem": "मेन्यू की चीज़", "switch": "स्विच", "slider": "स्लाइडर",
    "text": "टेक्स्ट", "log": "लॉग", "group": "समूह", "region": "हिस्सा", "dialog": "डायलॉग", "form": "फ़ॉर्म",
    "spinbutton": "संख्या बॉक्स", "navigation": "नेविगेशन", "main": "मुख्य हिस्सा", "article": "लेख", "video": "वीडियो",
}
MONTHS = dict(zip(
    "January February March April May June July August September October November December".split(),
    "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split()))

GAPS = {"n": r"\d+", "n2": r"\d+", "m": r"\d+", "num": r"[\d.]+", "text": "[^”]*", "text2": "[^”]*",
        "role": r"[\w -]{1,30}"}


def fill(text, values):
    return re.sub(r"\{(\w+)\}", lambda gap: str(values.get(gap[1], gap[0])), text)


def t(text, lang="en", **values):
    """Text we are about to show, in the chosen language, with its gaps filled in."""
    return fill(HINDI.get(text, text) if lang == "hi" else text, values)


def _pattern(english):
    parts = re.split(r"(\{\w+\}|\[\w+\])", english)
    return re.compile("".join(
        f"(?P<{part[1:-1]}>{GAPS.get(part[1:-1], '.+?')})" if part.startswith("{")
        else f"(?:{part[1:-1]})?" if re.fullmatch(r"\[\w+\]", part) else re.escape(part)
        for part in parts), re.DOTALL)


_PATTERNS = [(_pattern(english), hindi) for english, hindi in HINDI.items() if re.search(r"\{\w+\}|\[\w+\]", english)]


@lru_cache(maxsize=5000)
def _whole(text):
    """The Hindi for text that one line of the list covers completely, or None."""
    if text in HINDI:
        return HINDI[text]
    for pattern, hindi in _PATTERNS:
        found = pattern.fullmatch(text)
        if not found:
            continue
        values = found.groupdict()
        for gap in ("item", "item2"):
            if gap in values:
                values[gap] = _whole(values[gap])
        if None in values.values():
            continue
        if "role" in values:
            values["role"] = ROLES.get(values["role"], values["role"])
        return fill(hindi, values)
    if text.endswith("."):
        shorter = _whole(text[:-1])
        return shorter and shorter + "।"
    return None


@lru_cache(maxsize=5000)
def _hindi(text):
    whole = _whole(text)
    if whole is not None:
        return whole
    # Several sentences: translate the longest beginning we know, then the rest.
    for end in sorted((gap.start() for gap in re.finditer(r"(?<=[.✓✗…)”]) ", text)), reverse=True):
        start = _whole(text[:end])
        if start is not None:
            return f"{start} {_hindi(text[end + 1:])}"
    return text


def translate(text, lang="en"):
    """Finished English text in the chosen language. Anything unknown stays as it is."""
    return _hindi(text) if lang == "hi" and text else text


def translate_date(date, lang="en"):
    return re.sub("|".join(MONTHS), lambda month: MONTHS[month[0]], date) if lang == "hi" else date


def translate_heard(heard, lang="en"):
    """What a screen reader said. Names and messages from the page stay as they are."""
    if lang != "hi":
        return heard
    item, said, message = heard.partition(". Message: ")
    if item.startswith("Top of page. "):
        item = "पेज की शुरुआत। " + item.removeprefix("Top of page. ")
    elif ", " in item:
        role, name = item.split(", ", 1)
        name = re.sub(r"^NO NAME", "कोई नाम नहीं", name)
        name = re.sub(r", contains '(.*)'$", r", इसमें लिखा है '\1'", name, flags=re.DOTALL)
        item = f"{ROLES.get(role, role)}, {name}"
    else:
        item = translate(item, lang)
    return item + (f"। संदेश: {translate(message, lang)}" if said else "")


def translate_action(action, lang="en"):
    if lang != "hi":
        return action
    pressed = re.fullmatch(r"pressed (.+)", action)
    typed = re.fullmatch(r"typed '(.*)'", action, re.DOTALL)
    return f"{pressed[1]} दबाया" if pressed else f"'{typed[1]}' टाइप किया" if typed else action
